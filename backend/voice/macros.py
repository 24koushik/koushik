import json
import os
import re
import tempfile
import threading
from pathlib import Path

MACROS_PATH = Path(__file__).resolve().parents[2] / "data" / "macros.json"
MAX_MACROS = 64
_FILE_LOCK = threading.Lock()
CLAUSE_SEPARATOR = re.compile(r",\s*(?:then\b)?|\b(?:and then|then|and)\b", re.I)


def normalize(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", "", text.lower().replace("-", " ")).split())


def load_macros() -> dict[str, str]:
    """Read the persisted voice macro lookup table safely under a file lock."""
    with _FILE_LOCK:
        return json.loads(MACROS_PATH.read_text(encoding="utf-8"))


def save_macros(macros: dict[str, str]) -> dict[str, str]:
    """Validate and atomically persist the user's voice macro lookup table."""
    if len(macros) > MAX_MACROS:
        raise ValueError(f"At most {MAX_MACROS} macros are supported.")
    normalized = {}
    for name, command in macros.items():
        key = normalize(name)
        if not key or len(key) > 80 or CLAUSE_SEPARATOR.search(key):
            raise ValueError(f"Invalid macro name: {name!r}")
        if key in normalized:
            raise ValueError(f"Duplicate macro name: {key}")
        if not command.strip() or len(command) > 500:
            raise ValueError(f"Invalid expansion for macro: {key}")
        normalized[key] = command.strip()

    with tempfile.NamedTemporaryFile(dir=MACROS_PATH.parent, delete=False) as output:
        temporary = Path(output.name)
    try:
        temporary.write_text(json.dumps(normalized, indent=2) + "\n", encoding="utf-8")
        with _FILE_LOCK:
            os.replace(temporary, MACROS_PATH)
    finally:
        temporary.unlink(missing_ok=True)
    return normalized


def expand_macros(text: str) -> str:
    macros = load_macros()
    # Expand each original clause once to avoid recursion.
    return ", ".join(
        macros.get(normalize(clause), clause.strip())
        for clause in CLAUSE_SEPARATOR.split(text)
    )
