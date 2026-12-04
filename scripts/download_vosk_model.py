"""Safely download and extract the offline Vosk small English speech model into assets/models/."""
from pathlib import Path
from urllib.parse import urlparse
import urllib.request
import zipfile

MODEL_NAME = "vosk-model-small-en-us-0.15"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024


def safe_extract_zip(zf: zipfile.ZipFile, destination: Path) -> None:
    """Extract zip members only within the resolved destination directory (prevents ZipSlip)."""
    root = destination.resolve()
    for member in zf.infolist():
        target = (root / member.filename).resolve()
        if not target.is_relative_to(root):
            raise ValueError(f"Unsafe path in archive: {member.filename}")
        if member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(member, "r") as src, target.open("wb") as dst:
            while chunk := src.read(65536):
                dst.write(chunk)


def download_https_file(url: str, output_path: Path) -> None:
    """Stream an HTTPS download with explicit scheme validation and byte limit."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("Only HTTPS download URLs are permitted.")
    req = urllib.request.Request(url, headers={"User-Agent": "AutoClashRoyale/1.0"})
    total = 0
    with urllib.request.urlopen(req, timeout=60) as resp, output_path.open("wb") as out:  # noqa: S310 - scheme verified above
        while chunk := resp.read(65536):
            total += len(chunk)
            if total > MAX_ARCHIVE_BYTES:
                raise ValueError("Downloaded archive exceeds maximum permitted size.")
            out.write(chunk)


def main() -> None:
    """Download and extract the offline Vosk speech model if not already present."""
    root = Path(__file__).resolve().parents[1]
    models_dir = root / "assets" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    target_dir = models_dir / MODEL_NAME

    if (target_dir / "am" / "final.mdl").is_file():
        print(f"Vosk model already present at {target_dir}")
        return

    zip_path = models_dir / f"{MODEL_NAME}.zip"
    try:
        print(f"Downloading {MODEL_URL} (~40 MB)...")
        download_https_file(MODEL_URL, zip_path)
        print("Extracting safely...")
        with zipfile.ZipFile(zip_path, "r") as zf:
            safe_extract_zip(zf, models_dir)
    finally:
        zip_path.unlink(missing_ok=True)
    print(f"Ready! Model extracted to {target_dir}")


if __name__ == "__main__":
    main()
