import numpy as np
import pytest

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
    frame[sy1:sy2, sx1:(sx1 + sx2) // 2] = (120, 30, 90)

    vision = VisionEngine(calib, tmp_path)
    vision.register_template(frame, slot_index=1, card_name="Valkyrie")

    state, debug_img = vision.analyze_with_debug(frame, match_active=True, draw=True)
    assert state.hand[0].card == "Valkyrie"
    assert state.hand[0].confidence >= 0.9
    assert 4 <= state.elixir <= 6
    assert debug_img.shape == frame.shape

def test_elixir_diagnostics_penalize_gaps_and_reset_between_matches(tmp_path):
    calib = load_calibration()
    calib["elixir"] = [0, 0, 1, 0.1]
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    frame[:10, :20] = (220, 40, 220)
    frame[:10, 40:50] = (220, 40, 220)
    vision = VisionEngine(calib, tmp_path)

    state, _, diagnostics = vision.diagnose(frame)
    assert state.elixir == 2
    assert state.elixir_confidence == 0.9
    assert diagnostics["elixir"]["segment_coverage"] == [
        1, 1, 0, 0, 1, 0, 0, 0, 0, 0
    ]
    assert diagnostics["slots"][0]["rejection"] == "no_templates"

    frame[:] = 0
    vision.analyze(frame, match_active=False)
    assert vision.analyze(frame).elixir == 0


def test_template_registration_rejects_path_outside_card_directory(tmp_path):
    vision = VisionEngine(load_calibration(), tmp_path)
    frame = np.zeros((100, 100, 3), dtype=np.uint8)

    with pytest.raises(ValueError, match="PNG basename"):
        vision.register_template(frame, 1, "Valkyrie", "../escaped.png")
    assert not (tmp_path / "escaped.png").exists()


@pytest.mark.parametrize("elixir", range(11))
def test_elixir_detects_each_full_segment_count(tmp_path, elixir):
    calib = load_calibration()
    calib["elixir"] = [0, 0, 1, 0.1]
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    frame[:10, :10 * elixir] = (220, 40, 220)

    state = VisionEngine(calib, tmp_path).analyze(frame)

    assert state.elixir == elixir
    assert state.elixir_confidence == 1
