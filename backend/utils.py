"""Shared filesystem safety helpers."""
import json
import os
from pathlib import Path
import tempfile
from typing import Any


def atomic_write_json(path: Path, payload: Any, *, indent: int | None = None) -> None:
    """Safely write JSON via a private temporary file, refusing symbolic links."""
    if path.is_symlink():
        raise ValueError(f"Refusing to write through symbolic link: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.stem}-",
        suffix=".tmp",
        delete=False,
    ) as handle:
        tmp_path = Path(handle.name)
        text = json.dumps(payload, indent=indent)
        handle.write(text + ("\n" if indent is not None else ""))
    try:
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)
