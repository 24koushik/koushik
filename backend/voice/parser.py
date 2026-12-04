import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from uuid import uuid4

from backend.models import Command, Position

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
}
FILLER = {"drop", "deploy", "place", "put", "play", "send", "use", "a", "the", "on", "in", "at", "to"}


def normalize(text: str) -> str:
    """Normalize text by lowercasing, replacing hyphens, and stripping punctuation."""
    return " ".join(re.sub(r"[^a-z0-9 ]", "", text.lower().replace("-", " ")).split())


def parse(text: str) -> list[Command]:
    """Parse natural-language deployment text into an ordered list of Command objects."""
    commands: list[Command] = []
    for clause in re.split(r",\s*(?:then\b)?|\b(?:and then|then|and)\b", text, flags=re.I):
        words = normalize(clause).split()
        if not words:
            continue
        cleaned = " ".join(word for word in words if word not in FILLER)
        zone = next(
            (name for name in sorted(ZONES, key=len, reverse=True) if cleaned.endswith(" " + name)),
            None,
        )
        if zone is None:
            raise ValueError("Specify a supported placement for each card.")
        spoken = cleaned[: -(len(zone) + 1)].strip()
        if not spoken:
            raise ValueError("Specify a card name before the placement.")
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
        if score < 0.83 or score - runner_up < 0.09:
            raise ValueError(f"Unrecognized or ambiguous card: {spoken}")
        x, y = ZONES[zone]
        commands.append(
            Command(
                command_id=str(uuid4()),
                card=card,
                position=Position(zone=zone, x=x, y=y),
                confidence=round(score, 4),
                original_text=clause.strip(),
            )
        )
    if not commands:
        raise ValueError("Enter a deployment command.")
    return commands
