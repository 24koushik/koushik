import json
import re
from pathlib import Path

MACROS_PATH = Path(__file__).resolve().parents[2] / "data" / "macros.json"


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", "", text.lower().replace("-", " ")).split())


def load_macros() -> dict[str, str]:
    if MACROS_PATH.is_file():
        raw = json.loads(MACROS_PATH.read_text(encoding="utf-8"))
        return {_normalize(k): str(v) for k, v in raw.items()}
    return {}


def save_macros(macros: dict[str, str]) -> dict[str, str]:
    cleaned = {_normalize(k): str(v) for k, v in macros.items() if _normalize(k) and str(v).strip()}
    MACROS_PATH.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")
    return cleaned


def expand_macros(text: str, macros: dict[str, str] | None = None) -> str:
    """Expand a matching voice macro phrase into its full command chain."""
    mapping = load_macros() if macros is None else macros
    key = _normalize(text)
    return mapping.get(key, text)
