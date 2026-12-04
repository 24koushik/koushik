"""Inspect saved gameplay screenshots and benchmark the vision pipeline locally."""
import argparse
import json
import sys
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.controller.adb import load_calibration
from backend.models import CalibrationConfig
from backend.vision.engine import VisionEngine


def benchmark(vision, frames, runs, draw):
    for frame in frames:
        vision.analyze_with_debug(frame, draw=draw)

    times = []
    for index in range(runs):
        frame = frames[index % len(frames)]
        start = perf_counter()
        vision.analyze_with_debug(frame, draw=draw)
        times.append((perf_counter() - start) * 1000)

    p50, p95 = np.percentile(times, [50, 95])
    return {
        "samples": runs,
        "mean_ms": round(float(np.mean(times)), 3),
        "p50_ms": round(float(p50), 3),
        "p95_ms": round(float(p95), 3),
        "max_ms": round(max(times), 3),
        "frames_at_or_over_30_ms": sum(value >= 30 for value in times),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screenshots", type=Path, nargs="+", help="Screenshots in capture order")
    parser.add_argument("--out", type=Path, default=Path("debug_output.png"), help="First annotated frame")
    parser.add_argument("--report", type=Path, help="Save frame diagnostics and benchmark as JSON")
    parser.add_argument("--calibration", type=Path, help="Use a local calibration JSON for this run")
    parser.add_argument("--runs", type=int, default=0, help="Timed frames per mode after warm-up")
    parser.add_argument("--template-root", type=Path, help="Override the local card template directory")
    args = parser.parse_args()
    if args.runs < 0:
        parser.error("--runs must be nonnegative")

    try:
        calibration = (
            CalibrationConfig.model_validate_json(args.calibration.read_text(encoding="utf-8-sig")).model_dump()
            if args.calibration else load_calibration()
        )
    except (OSError, ValueError) as error:
        parser.error(f"Could not load calibration: {error}")
    frames = []
    for path in args.screenshots:
        frame = cv2.imread(str(path))
        if frame is None:
            parser.error(f"Could not read image: {path}")
        frames.append(frame)

    root = Path(__file__).resolve().parents[1]
    vision = VisionEngine(calibration, args.template_root or root / "assets" / "cards")
    report = {"template_count": len(vision.templates), "frames": []}
    for index, (path, frame) in enumerate(zip(args.screenshots, frames)):
        state, image, diagnostics = vision.diagnose(frame)
        if index == 0 and not cv2.imwrite(str(args.out), image):
            parser.error(f"Could not save annotated frame: {args.out}")
        report["frames"].append({
            "path": str(path),
            "state": state.model_dump(),
            "diagnostics": diagnostics,
        })

    if args.runs:
        report["benchmark"] = {
            "scope": "VisionEngine only, excluding screenshot capture, decoding and file writes",
            "without_overlay": benchmark(vision, frames, args.runs, draw=False),
            "with_overlay": benchmark(vision, frames, args.runs, draw=True),
        }

    output = json.dumps(report, indent=2)
    if args.report:
        args.report.write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
