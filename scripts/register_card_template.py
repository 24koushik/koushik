"""Register a card template from a saved gameplay screenshot."""
import argparse
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.controller.adb import load_calibration
from backend.vision.engine import VisionEngine


def main():
    parser = argparse.ArgumentParser(description="Crop and register a card template from a screenshot.")
    parser.add_argument("screenshot", type=Path, help="Path to gameplay screenshot PNG/JPG")
    parser.add_argument("slot", type=int, choices=[1, 2, 3, 4], help="Hand slot number (1-4)")
    parser.add_argument("card", type=str, help="Exact card name from data/cards.json")
    parser.add_argument("--name", default="template.png", help="Output filename inside assets/cards/<Card>/")
    args = parser.parse_args()

    frame = cv2.imread(str(args.screenshot))
    if frame is None:
        raise SystemExit(f"Could not read image: {args.screenshot}")

    root = Path(__file__).resolve().parents[1]
    engine = VisionEngine(load_calibration(), root / "assets" / "cards")
    out = engine.register_template(frame, args.slot, args.card, args.name)
    print(f"Saved template to {out}")


if __name__ == "__main__":
    main()
