import numpy as np

from backend.controller.adb import load_calibration, map_position, slot_center
from backend.models import Position
from backend.vision.engine import VisionEngine


def test_coordinate_mapping():
    calib = load_calibration()
    x, y = map_position(Position(zone="middle", x=0.5, y=0.5), calib["arena"], 1080, 1920)
    assert 0 <= x < 1080
    assert 0 <= y < 1920

    sx, sy = slot_center(1, calib["slots"], 1080, 1920)
    assert 0 <= sx < 1080
    assert 0 <= sy < 1920


def test_vision_engine_on_synthetic_frame(tmp_path):
    calib = load_calibration()
    frame = np.zeros((1000, 500, 3), dtype=np.uint8)

    # Paint half of the elixir bar in magenta/purple HSV range (BGR: high B and R, low G)
    el, et, er, eb = calib["elixir"]
    x1, y1, x2, y2 = round(el * 500), round(et * 1000), round(er * 500), round(eb * 1000)
    mid_x = x1 + (x2 - x1) // 2
    frame[y1:y2, x1:mid_x] = (220, 40, 220)

    # Paint a distinct pattern in slot 1 and register it as Valkyrie
    sl, st, sr, sb = calib["slots"][0]
    sx1, sy1, sx2, sy2 = round(sl * 500), round(st * 1000), round(sr * 500), round(sb * 1000)
    frame[sy1:sy2, sx1:sx2] = (50, 180, 240)

    vision = VisionEngine(calib, tmp_path)
    vision.register_template(frame, slot_index=1, card_name="Valkyrie")

    state, debug_img = vision.analyze_with_debug(frame, match_active=True, draw=True)
    assert state.hand[0].card == "Valkyrie"
    assert state.hand[0].confidence >= 0.9
    assert 4 <= state.elixir <= 6
    assert debug_img.shape == frame.shape
