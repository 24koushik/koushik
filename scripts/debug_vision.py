"""Run VisionEngine on a saved screenshot and save an annotated debug image."""
import argparse
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.controller.adb import load_calibration
from backend.vision.engine import VisionEngine


def main():
    parser = argparse.ArgumentParser(description="Test VisionEngine on a saved screenshot.")
    parser.add_argument("screenshot", type=Path, help="Path to screenshot")
    parser.add_argument("--out", type=Path, default=Path("debug_output.png"), help="Annotated output path")
    args = parser.parse_args()

    frame = cv2.imread(str(args.screenshot))
    if frame is None:
        raise SystemExit(f"Could not read image: {args.screenshot}")

    root = Path(__file__).resolve().parents[1]
    vision = VisionEngine(load_calibration(), root / "assets" / "cards")
    state, debug_img = vision.analyze_with_debug(frame, match_active=True, draw=True)
    cv2.imwrite(str(args.out), debug_img)
    print(state.model_dump_json(indent=2))
    print(f"Saved annotated debug frame to {args.out}")


if __name__ == "__main__":
    main()
