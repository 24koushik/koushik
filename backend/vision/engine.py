from collections import deque
from pathlib import Path
from statistics import median
from time import time

from backend.models import GameState, HandCard
from backend.voice.parser import CARDS


class VisionEngine:
    """OpenCV-based card recognition (template matching) and elixir detection (HSV)."""

    def __init__(self, calibration: dict, template_root: Path):
        import cv2

        self.cv = cv2
        self.config = calibration
        self.template_root = Path(template_root)
        self.elixir_history: deque[int] = deque(maxlen=3)
        self.templates: list[tuple[str, object]] = []
        self.reload_templates()

    def reload_templates(self) -> int:
        self.templates.clear()
        for name in CARDS:
            card_dir = self.template_root / name
            if not card_dir.exists():
                continue
            for path in card_dir.glob("*.png"):
                image = self.cv.imread(str(path))
                if image is not None:
                    self.templates.append((name, self.cv.resize(image, (48, 48))))
        return len(self.templates)

    @staticmethod
    def crop(frame, bounds):
        height, width = frame.shape[:2]
        left, top, right, bottom = bounds
        region = frame[
            round(top * height) : round(bottom * height),
            round(left * width) : round(right * width),
        ]
        if not region.size:
            raise ValueError("Calibration region is empty for this frame.")
        return region

    def template_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for name, _ in self.templates:
            counts[name] = counts.get(name, 0) + 1
        return counts

    def delete_templates(self, card_name: str) -> int:
        if card_name not in CARDS:
            raise ValueError(f"Unknown card: {card_name}")
        card_dir = self.template_root / card_name
        removed = 0
        if card_dir.exists():
            for path in card_dir.glob("*.png"):
                path.unlink()
                removed += 1
            try:
                card_dir.rmdir()
            except OSError:
                pass
        self.reload_templates()
        return removed

    def register_template(self, frame, slot_index: int, card_name: str, filename: str = "template.png") -> Path:
        """Crop a hand slot from a gameplay frame and save it as a card template."""
        if card_name not in CARDS:
            raise ValueError(f"Unknown card: {card_name}")
        if not 1 <= slot_index <= 4:
            raise ValueError("slot_index must be between 1 and 4.")
        bounds = self.config["slots"][slot_index - 1]
        roi = self.crop(frame, bounds)
        target_dir = self.template_root / card_name
        target_dir.mkdir(parents=True, exist_ok=True)
        out_path = target_dir / filename
        self.cv.imwrite(str(out_path), self.cv.resize(roi, (48, 48)))
        self.reload_templates()
        return out_path

    def analyze(self, frame, *, match_active: bool = True) -> GameState:
        state, _ = self.analyze_with_debug(frame, match_active=match_active, draw=False)
        return state

    def analyze_with_debug(
        self,
        frame,
        *,
        match_active: bool = True,
        draw: bool = True,
        battle_bounds: list[float] | None = None,
    ):
        import numpy as np

        cv = self.cv
        height, width = frame.shape[:2]
        hand: list[HandCard] = []
        debug_img = frame.copy() if draw else None

        if draw and "arena" in self.config:
            al, at, ar, ab = self.config["arena"]
            cv.rectangle(
                debug_img,
                (round(al * width), round(at * height)),
                (round(ar * width), round(ab * height)),
                (255, 220, 0),
                2,
            )

        if draw and battle_bounds:
            bl, bt, br, bb = battle_bounds
            bx1, by1, bx2, by2 = round(bl * width), round(bt * height), round(br * width), round(bb * height)
            bcolor = (240, 210, 60) if match_active else (100, 140, 255)
            cv.rectangle(debug_img, (bx1, by1), (bx2, by2), bcolor, 2)
            cv.putText(
                debug_img,
                "HUD: Battle" if match_active else "HUD: Idle",
                (bx1, max(16, by1 - 6)),
                cv.FONT_HERSHEY_SIMPLEX,
                0.45,
                bcolor,
                1,
            )

        for index, bounds in enumerate(self.config["slots"], 1):
            image = cv.resize(self.crop(frame, bounds), (48, 48))
            scores: dict[str, float] = {}
            for name, template in self.templates:
                score = float(cv.matchTemplate(image, template, cv.TM_SQDIFF_NORMED)[0, 0])
                scores[name] = max(scores.get(name, 0.0), 1.0 - score)
            ranked = sorted(((score, name) for name, score in scores.items()), reverse=True)
            best, name = ranked[0] if ranked else (0.0, None)
            runner_up = ranked[1][0] if len(ranked) > 1 else 0.0
            if best < self.config.get("card_threshold", 0.88) or (len(ranked) > 1 and best - runner_up < 0.04):
                name = None
            conf = round(best, 4) if name else 0.0
            hand.append(
                HandCard(
                    slot=index,
                    card=name,
                    cost=CARDS[name]["cost"] if name else None,
                    confidence=conf,
                )
            )
            if draw:
                l, t, r, b = bounds
                x1, y1, x2, y2 = round(l * width), round(t * height), round(r * width), round(b * height)
                color = (0, 230, 120) if name else (80, 80, 255)
                cv.rectangle(debug_img, (x1, y1), (x2, y2), color, 2)
                label = f"S{index}: {name or '?'} ({conf:.0%})"
                cv.putText(debug_img, label, (x1, max(16, y1 - 6)), cv.FONT_HERSHEY_SIMPLEX, 0.45, color, 1)

        hsv = cv.cvtColor(self.crop(frame, self.config["elixir"]), cv.COLOR_BGR2HSV)
        lower, upper = self.config.get("elixir_hsv", [[125, 90, 90], [179, 255, 255]])
        columns = (cv.inRange(hsv, np.array(lower), np.array(upper)) > 0).mean(axis=0) >= 0.35
        coverage = [float(segment.mean()) for segment in np.array_split(columns, 10) if segment.size]
        filled = next((i for i, value in enumerate(coverage) if value < 0.65), len(coverage))
        stray = any(value >= 0.65 for value in coverage[filled:])
        confidence = sum(value >= 0.65 or value <= 0.20 for value in coverage) / 10.0
        if stray:
            confidence = min(confidence, 0.5)
        self.elixir_history.append(filled)

        if draw:
            el, et, er, eb = self.config["elixir"]
            ex1, ey1, ex2, ey2 = round(el * width), round(et * height), round(er * width), round(eb * height)
            cv.rectangle(debug_img, (ex1, ey1), (ex2, ey2), (220, 100, 255), 2)
            cv.putText(
                debug_img,
                f"Elixir: {median(self.elixir_history)} ({confidence:.0%})",
                (ex1, max(16, ey1 - 6)),
                cv.FONT_HERSHEY_SIMPLEX,
                0.5,
                (220, 100, 255),
                1,
            )

        state = GameState(
            timestamp=time(),
            match_active=match_active,
            connected=True,
            simulated=False,
            elixir=float(median(self.elixir_history)),
            elixir_confidence=round(confidence, 4),
            hand=hand,
            screen_width=width,
            screen_height=height,
        )
        return state, debug_img
