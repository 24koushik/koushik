import json
import re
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
POINTER_ZONES = {"here", "there", "pointer", "mouse", "cursor", "this spot"}


def match_card(spoken: str, min_score: float = 0.80, min_margin: float = 0.08) -> tuple[str, float]:
    """Fuzzy-match a spoken card phrase against CARDS and aliases, rejecting ambiguous matches."""
    for name, details in CARDS.items():
        if any(spoken == normalize(alias) for alias in [name, *details["aliases"]]):
            return name, 1.0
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


GRID_ROWS = "ABCDEFGH"
GRID_COLS = 6
ROW_WORDS = {
    "a": "A",
    "b": "B",
    "be": "B",
    "bee": "B",
    "c": "C",
    "see": "C",
    "sea": "C",
    "d": "D",
    "dee": "D",
    "e": "E",
    "ee": "E",
    "f": "F",
    "ef": "F",
    "g": "G",
    "gee": "G",
    "h": "H",
    "aitch": "H",
    "alpha": "A",
    "bravo": "B",
    "charlie": "C",
    "delta": "D",
    "echo": "E",
    "foxtrot": "F",
    "golf": "G",
    "hotel": "H",
}
NUMBER_WORDS = {
    "one": "1",
    "won": "1",
    "two": "2",
    "to": "2",
    "too": "2",
    "three": "3",
    "tree": "3",
    "four": "4",
    "for": "4",
    "five": "5",
    "six": "6",
}


def grid_to_xy(label: str) -> tuple[float, float]:
    """Convert an A1..H6 grid label to normalized (x, y) center coordinates."""
    row_idx = GRID_ROWS.index(label[0].upper())
    col_idx = int(label[1:]) - 1
    return round((col_idx + 0.5) / GRID_COLS, 4), round((row_idx + 0.5) / len(GRID_ROWS), 4)


def _extract_grid(words: list[str]) -> tuple[str, list[str]] | None:
    """Match trailing '<row><col>' or '<row> <col>' (including spoken numbers/letters) from words."""
    if not words:
        return None
    last = NUMBER_WORDS.get(words[-1], words[-1])
    if len(last) == 2 and last[0].upper() in GRID_ROWS and last[1] in "123456":
        return last.upper(), words[:-1]
    if len(words) >= 2:
        row = ROW_WORDS.get(words[-2].lower())
        col = NUMBER_WORDS.get(words[-1], words[-1])
        if row is not None and col in {"1", "2", "3", "4", "5", "6"}:
            return f"{row}{col}", words[:-2]
    return None


def _split_clauses(text: str) -> list[str]:
    """Split chained commands while keeping '<card>, <position>' intact."""
    parts = re.split(r",\s*(?=then\b)|\b(?:and then|then|and)\b", text, flags=re.I)
    clauses: list[str] = []
    for part in parts:
        sub = [s.strip() for s in part.split(",") if s.strip()]
        if len(sub) <= 1:
            if part.strip():
                clauses.append(part.strip())
            continue
        buf = sub[0]
        for nxt in sub[1:]:
            buf_words = normalize(buf).split()
            buf_clean = " ".join(w for w in buf_words if w not in FILLER)
            has_zone = (
                _extract_grid(buf_words) is not None
                or any(buf_clean.endswith(" " + z) for z in ZONES)
                or any(buf_clean.endswith(" " + r) for r in RELATIVE_OFFSETS)
                or any(buf_clean.endswith(" " + p) for p in POINTER_ZONES)
            )
            if has_zone:
                clauses.append(buf)
                buf = nxt
            else:
                buf = f"{buf} {nxt}"
        if buf.strip():
            clauses.append(buf.strip())
    return clauses


def parse(
    text: str,
    previous_position: Position | None = None,
    pointer_position: Position | None = None,
) -> list[Command]:
    """Parse natural-language deployment text into an ordered list of Command objects."""
    commands: list[Command] = []
    for clause in _split_clauses(expand_macros(text)):
        words = normalize(clause).split()
        if not words:
            continue
        grid_match = _extract_grid(words)
        if grid_match is not None:
            zone, rest = grid_match
            spoken = " ".join(word for word in rest if word not in FILLER).strip()
            if not spoken:
                raise ValueError("Specify a card name before the placement.")
            card, confidence = match_card(spoken)
            x, y = grid_to_xy(zone)
        else:
            cleaned = " ".join(word for word in words if word not in FILLER)
            all_zones = ZONES.keys() | RELATIVE_OFFSETS.keys() | POINTER_ZONES
            zone = next(
                (name for name in sorted(all_zones, key=len, reverse=True) if cleaned.endswith(" " + name)),
                None,
            )
            if zone is None:
                if pointer_position is not None and cleaned:
                    try:
                        card, confidence = match_card(cleaned)
                    except ValueError:
                        raise ValueError("Specify a supported placement for each card.")
                    x, y = pointer_position.x, pointer_position.y
                    zone = pointer_position.zone if pointer_position.zone not in ("", "pointer") else "pointer"
                else:
                    raise ValueError("Specify a supported placement for each card.")
            else:
                spoken = cleaned[: -(len(zone) + 1)].strip()
                if not spoken:
                    raise ValueError("Specify a card name before the placement.")
                card, confidence = match_card(spoken)
                if zone in POINTER_ZONES:
                    if pointer_position is None:
                        raise ValueError("Move the mouse pointer over the arena before deploying at pointer.")
                    x, y = pointer_position.x, pointer_position.y
                    zone = pointer_position.zone if pointer_position.zone not in ("", "pointer") else "pointer"
                elif zone in RELATIVE_OFFSETS:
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
