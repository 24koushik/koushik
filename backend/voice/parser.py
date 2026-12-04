import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from uuid import uuid4

from backend.models import Command, Position
from backend.voice.macros import expand_macros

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

RELATIVE_OFFSETS: dict[str, tuple[float, float]] = {
    "little further left": (-0.10, 0.0),
    "further left": (-0.10, 0.0),
    "more left": (-0.10, 0.0),
    "bit left": (-0.08, 0.0),
    "little further right": (0.10, 0.0),
    "further right": (0.10, 0.0),
    "more right": (0.10, 0.0),
    "bit right": (0.08, 0.0),
    "bit higher": (0.0, -0.08),
    "little higher": (0.0, -0.08),
    "further up": (0.0, -0.08),
    "more up": (0.0, -0.08),
    "bit lower": (0.0, 0.08),
    "little lower": (0.0, 0.08),
    "further back": (0.0, 0.08),
    "more back": (0.0, 0.08),
}


def normalize(text: str) -> str:
    """Normalize text by lowercasing, replacing hyphens, and stripping punctuation."""
    return " ".join(re.sub(r"[^a-z0-9 ]", "", text.lower().replace("-", " ")).split())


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


def _clamp(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 4)


def parse(text: str, last_position: Position | None = None) -> list[Command]:
    """Parse natural-language deployment text (with macro & relative support) into Commands."""
    expanded = expand_macros(text)
    commands: list[Command] = []
    anchor = last_position

    for clause in re.split(r",\s*(?:then\b)?|\b(?:and then|then|and)\b", expanded, flags=re.I):
        words = normalize(clause).split()
        if not words:
            continue
        cleaned = " ".join(word for word in words if word not in FILLER)

        rel_match = next(
            (phrase for phrase in sorted(RELATIVE_OFFSETS, key=len, reverse=True) if cleaned.endswith(" " + phrase)),
            None,
        )
        if rel_match is not None:
            if anchor is None:
                raise ValueError("No previous position available for relative placement.")
            spoken = cleaned[: -(len(rel_match) + 1)].strip()
            if not spoken:
                raise ValueError("Specify a card name before the placement.")
            card, confidence = match_card(spoken)
            dx, dy = RELATIVE_OFFSETS[rel_match]
            pos = Position(
                zone=f"{anchor.zone} ({rel_match})",
                x=_clamp(anchor.x + dx),
                y=_clamp(anchor.y + dy),
            )
            anchor = pos
            commands.append(
                Command(
                    command_id=str(uuid4()),
                    card=card,
                    position=pos,
                    confidence=confidence,
                    original_text=clause.strip(),
                )
            )
            continue

        zone = next(
            (name for name in sorted(ZONES, key=len, reverse=True) if cleaned.endswith(" " + name)),
            None,
        )
        if zone is None:
            raise ValueError("Specify a supported placement for each card.")
        spoken = cleaned[: -(len(zone) + 1)].strip()
        if not spoken:
            raise ValueError("Specify a card name before the placement.")
        card, confidence = match_card(spoken)
        x, y = ZONES[zone]
        pos = Position(zone=zone, x=x, y=y)
        anchor = pos
        commands.append(
            Command(
                command_id=str(uuid4()),
                card=card,
                position=pos,
                confidence=confidence,
                original_text=clause.strip(),
            )
        )
    if not commands:
        raise ValueError("Enter a deployment command.")
    return commands
