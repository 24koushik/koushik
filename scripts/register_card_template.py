"""Register labeled card slots from a saved gameplay screenshot."""
import argparse
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.controller.adb import load_calibration
from backend.models import CalibrationConfig
from backend.vision.engine import VisionEngine
from backend.voice.parser import CARDS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screenshot", type=Path)
    parser.add_argument("slot", type=int, choices=range(1, 5), nargs="?")
    parser.add_argument("card", choices=CARDS, nargs="?")
    parser.add_argument("--label", action="append", default=[], metavar="SLOT=CARD",
                        help="Repeat to register several slots from one screenshot")
    parser.add_argument("--name", help="Output PNG basename (default: screenshot stem and slot)")
    parser.add_argument("--force", action="store_true", help="Replace an existing template")
    parser.add_argument("--calibration", type=Path, help="Use a local calibration JSON for this run")
    parser.add_argument("--template-root", type=Path, help="Override the local card template directory")
    args = parser.parse_args()

    labels = {}
    if args.slot is not None or args.card is not None:
        if args.label or args.slot is None or args.card is None:
            parser.error("Supply a slot and card together or use --label.")
        labels[args.slot] = args.card
    for label in args.label:
        slot, _, card = label.partition("=")
        if slot not in {"1", "2", "3", "4"} or card not in CARDS:
            parser.error(f"Expected SLOT=CARD with slot 1-4 and an exact card name: {label}")
        if int(slot) in labels:
            parser.error(f"Slot {slot} was labeled twice.")
        labels[int(slot)] = card
    if not labels:
        parser.error("Supply at least one slot and card.")
    if args.name and len(labels) != 1:
        parser.error("--name requires a single labeled slot.")

    frame = cv2.imread(str(args.screenshot))
    if frame is None:
        parser.error(f"Could not read image: {args.screenshot}")
    try:
        calibration = (
            CalibrationConfig.model_validate_json(args.calibration.read_text(encoding="utf-8-sig")).model_dump()
            if args.calibration else load_calibration()
        )
    except (OSError, ValueError) as error:
        parser.error(f"Could not load calibration: {error}")

    root = args.template_root or Path(__file__).resolve().parents[1] / "assets" / "cards"
    engine = VisionEngine(calibration, root)
    filenames = {
        slot: args.name or f"{args.screenshot.stem}-slot{slot}.png" for slot in labels
    }
    try:
        for slot, card in labels.items():
            if not args.force and (root / card / filenames[slot]).exists():
                parser.error(f"Template already exists for slot {slot}. Use --force to replace it.")
            engine.crop(frame, calibration["slots"][slot - 1])

        for slot, card in labels.items():
            path = engine.register_template(frame, slot, card, filenames[slot])
            print(f"Saved slot {slot} ({card}) to {path}")
    except (ValueError, OSError, KeyError, IndexError, TypeError, cv2.error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
