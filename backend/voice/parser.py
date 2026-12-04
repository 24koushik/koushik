import json
from difflib import SequenceMatcher
from pathlib import Path
from uuid import uuid4

from backend.models import Command, Position
from backend.voice.macros import CLAUSE_SEPARATOR, expand_macros, normalize

DATA = Path(__file__).resolve().parents[2] / "data"
CARDS = json.loads((DATA / "cards.json").read_text(encoding="utf-8"))
ZONES = json.loads((DATA / "arena_config.json").read_text(encoding="utf-8"))

CONTROL = {
    "cancel the next command": "cancel",
    "cancel next command": "cancel",
    "cancel": "cancel",
    "clear the queue": "clear",
    "clear queue": "clear",
    "stop listening": "stop",
    "emergency stop": "emergency",
    "stop everything": "emergency",
}

FILLER = {
    "drop",
    "deploy",
    "place",
    "put",
    "play",
    "send",
    "use",
    "throw",
    "cast",
    "spawn",
    "please",
    "a",
    "an",
    "the",
    "on",
    "in",
    "at",
    "to",
    "into",
}


RELATIVE_OFFSETS = {
    "little further left": (-0.10, 0.0),
    "more left": (-0.10, 0.0),
    "little further right": (0.10, 0.0),
    "more right": (0.10, 0.0),
    "bit higher": (0.0, -0.08),
    "further up": (0.0, -0.08),
    "bit lower": (0.0, 0.08),
    "further back": (0.0, 0.08),
}


def match_card(spoken: str, min_score: float = 0.80, min_margin: float = 0.08) -> tuple[str, float]:
    """Fuzzy-match a spoken card phrase against CARDS and aliases, rejecting ambiguous matches."""
    scores = sorted(
        (
            max(
                SequenceMatcher(None, spoken, normalize(alias)).ratio()
                for alias in [name, *details["aliases"]]
            ),
            name,
        )
        for name, details in CARDS.items()
    )
    score, card = scores[-1]
    runner_up = scores[-2][0] if len(scores) > 1 else 0.0
    if score < min_score or (len(scores) > 1 and score - runner_up < min_margin):
        raise ValueError(f"Unrecognized or ambiguous card: {spoken}")
    return card, round(score, 4)


def parse(text: str, previous_position: Position | None = None) -> list[Command]:
    """Parse natural-language deployment text into an ordered list of Command objects."""
    commands: list[Command] = []
    for clause in CLAUSE_SEPARATOR.split(expand_macros(text)):
        words = normalize(clause).split()
        if not words:
            continue
        cleaned = " ".join(word for word in words if word not in FILLER)
        zone = next(
            (name for name in sorted(ZONES.keys() | RELATIVE_OFFSETS.keys(), key=len, reverse=True) if cleaned.endswith(" " + name)),
            None,
        )
        if zone is None:
            raise ValueError("Specify a supported placement for each card.")
        spoken = cleaned[: -(len(zone) + 1)].strip()
        if not spoken:
            raise ValueError("Specify a card name before the placement.")
        card, confidence = match_card(spoken)
        if zone in RELATIVE_OFFSETS:
            if previous_position is None:
                raise ValueError("Use an absolute placement before a relative placement.")
            dx, dy = RELATIVE_OFFSETS[zone]
            x = max(0.0, min(1.0, previous_position.x + dx))
            y = max(0.0, min(1.0, previous_position.y + dy))
            zone = f"relative {zone}"
        else:
            x, y = ZONES[zone]
        previous_position = Position(zone=zone, x=x, y=y)
        commands.append(
            Command(
                command_id=str(uuid4()),
                card=card,
                position=previous_position,
                confidence=confidence,
                original_text=clause.strip(),
            )
        )
    if not commands:
        raise ValueError("Enter a deployment command.")
    return commands
