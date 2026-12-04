"""Download and extract the offline Vosk small English speech model into assets/models/."""
import urllib.request
import zipfile
from pathlib import Path

MODEL_NAME = "vosk-model-small-en-us-0.15"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"


def main():
    root = Path(__file__).resolve().parents[1]
    models_dir = root / "assets" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    target_dir = models_dir / MODEL_NAME

    if (target_dir / "am" / "final.mdl").is_file():
        print(f"Vosk model already present at {target_dir}")
        return

    zip_path = models_dir / f"{MODEL_NAME}.zip"
    print(f"Downloading {MODEL_URL} (~40 MB)...")
    urllib.request.urlretrieve(MODEL_URL, zip_path)
    print("Extracting...")
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(models_dir)
    zip_path.unlink(missing_ok=True)
    print(f"Ready! Model extracted to {target_dir}")


if __name__ == "__main__":
    main()
