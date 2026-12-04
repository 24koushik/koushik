"""Frozen phone frame storage, HUD verification, and elixir HSV calibration."""
import json
from pathlib import Path

from backend.utils import atomic_write_json

MAX_FRAME_BYTES = 10 * 1024 * 1024


class PhoneSetup:
    """Manage a repeatable frozen screenshot and persistent Battle HUD reference."""

    def __init__(self, path: Path):
        self.path = path
        self.frozen = None
        self.frozen_png = None
        self.revision = 0
        self.reference = None
        if path.is_file() and not path.is_symlink():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and {"bounds", "shape", "sample"} <= loaded.keys():
                    self.reference = loaded
            except (OSError, json.JSONDecodeError):
                self.reference = None

    def clear_frame(self) -> None:
        """Discard the active frozen calibration image and increment revision."""
        self.frozen = self.frozen_png = None
        self.revision += 1

    def freeze(self, png: bytes) -> int:
        """Decode and pin a captured PNG screenshot for calibration and teaching."""
        self.frozen = self.decode(png)
        self.frozen_png = png
        self.revision += 1
        return self.revision

    @staticmethod
    def decode(png: bytes):
        """Decode a bounded PNG byte buffer into a BGR numpy array."""
        import cv2
        import numpy as np

        if not png or len(png) > MAX_FRAME_BYTES:
            raise ValueError("Phone frame size is invalid or exceeds limit.")
        frame = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError("The phone frame could not be decoded.")
        return frame

    @staticmethod
    def sample(frame, bounds):
        """Extract a normalized grayscale 32x32 patch from a calibrated region."""
        import cv2

        h, w = frame.shape[:2]
        left, top, right, bottom = bounds
        patch = frame[round(top * h):round(bottom * h), round(left * w):round(right * w)]
        if not patch.size or min(patch.shape[:2]) < 8:
            raise ValueError("Select a larger static battle HUD detail.")
        return cv2.cvtColor(cv2.resize(patch, (32, 32), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)

    def clear_reference(self) -> None:
        """Remove the saved Battle HUD verification file from disk."""
        if self.path.is_file() and not self.path.is_symlink():
            self.path.unlink()
        self.reference = None

    @staticmethod
    def sample_elixir_hsv(frame, x_norm: float, y_norm: float) -> list[list[int]]:
        """Compute bounded HSV lower/upper filter bounds around a sampled elixir pixel."""
        import cv2
        import numpy as np

        h, w = frame.shape[:2]
        cx = min(w - 1, max(0, round(x_norm * (w - 1))))
        cy = min(h - 1, max(0, round(y_norm * (h - 1))))
        patch = frame[max(0, cy - 2):min(h, cy + 3), max(0, cx - 2):min(w, cx + 3)]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        med_h, med_s, med_v = np.median(hsv.reshape(-1, 3), axis=0)
        if med_s < 55 or med_v < 55:
            raise ValueError("Click inside a bright filled segment of the elixir bar.")
        hue_i = int(round(med_h))
        sat_min = max(45, int(round(med_s)) - 75)
        val_min = max(45, int(round(med_v)) - 75)
        return [[max(0, hue_i - 18), sat_min, val_min], [min(179, hue_i + 18), 255, 255]]

    def teach_match(self, bounds) -> None:
        """Persist a normalized static Battle HUD reference region atomically."""
        sample = self.sample(self.frozen, bounds)
        if sample.std() < 12:
            raise ValueError("Select a battle-only HUD detail with more contrast.")
        data = {"bounds": bounds, "shape": list(self.frozen.shape[:2]), "sample": sample.tolist()}
        atomic_write_json(self.path, data)
        self.reference = data

    def match_visible(self, frame) -> bool:
        """Check whether the saved Battle HUD template is currently visible on screen."""
        import cv2
        import numpy as np

        data = self.reference
        if not data:
            return False
        h, w = frame.shape[:2]
        example_h, example_w = data["shape"]
        if abs(w / h - example_w / example_h) > 0.02:
            return False
        current = self.sample(frame, data["bounds"])
        example = np.array(data["sample"], dtype=np.uint8)
        score = cv2.matchTemplate(current, example, cv2.TM_CCOEFF_NORMED)[0, 0]
        return bool(score >= 0.9)
