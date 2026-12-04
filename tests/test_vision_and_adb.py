import asyncio

import numpy as np
import cv2

from backend.controller.adb import RealGameController, load_calibration, map_position, slot_center
from backend.controller.phone_setup import PhoneSetup
from backend.controller.video import PhoneVideo
from backend.mock.game import MockGame
from backend.models import HandCard, Position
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

    # Stray spell flash on empty right side of elixir bar does not inflate elixir count
    frame_with_glare = frame.copy()
    frame_with_glare[y1:y2, x2 - 40 : x2] = (220, 40, 220)
    vision.elixir_history.clear()
    glare_state = vision.analyze(frame_with_glare, match_active=True)
    assert 4 <= glare_state.elixir <= 6
    assert glare_state.elixir_confidence <= 0.5


def test_phone_reference_only_accepts_matching_live_hud(tmp_path):
    setup = PhoneSetup(tmp_path / "battle.json")
    battle = np.zeros((180, 90, 3), dtype=np.uint8)
    battle[32:50, 14:42] = (255, 255, 255)
    menu = np.zeros_like(battle)
    _, png = cv2.imencode(".png", battle)
    revision = setup.freeze(png.tobytes())
    assert not setup.match_visible(battle)
    setup.teach_match([0.1, 0.1, 0.6, 0.4])

    reopened = PhoneSetup(setup.path)
    assert reopened.match_visible(battle)
    assert not reopened.match_visible(menu)
    assert not reopened.match_visible(np.zeros((90, 180, 3), dtype=np.uint8))
    setup.clear_frame()
    assert setup.revision != revision
    assert setup.frozen_png is None


def test_phone_video_reconnects_after_a_transport_drop(monkeypatch, tmp_path):
    async def scenario():
        server = tmp_path / "scrcpy-server"
        server.touch()
        monkeypatch.setenv("SCRCPY_SERVER_PATH", str(server))
        video = PhoneVideo(None)
        connected_again = asyncio.Event()
        calls = []

        async def open_video(*_):
            calls.append(True)
            if len(calls) == 1:
                raise OSError("USB disconnected")
            connected_again.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(video, "read_stream", open_video)
        task = asyncio.create_task(video.run())
        try:
            await asyncio.wait_for(connected_again.wait(), 3)
            assert len(calls) == 2
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_live_controller_checks_phone_then_verifies_rotation(monkeypatch):
    from time import time

    monkeypatch.setenv("ALLOW_LIVE_INPUT", "1")

    async def scenario():
        class AuthorizedPhone:
            def __init__(self):
                self.taps = []

            async def game_in_foreground(self):
                return True

            async def tap(self, x, y):
                self.taps.append((x, y))
                if len(self.taps) == 2:
                    asyncio.get_running_loop().call_later(0.02, publish_rotation)

        def publish_rotation():
            hand = [HandCard(slot=1, card="Minions", cost=3, confidence=0.99), *before.hand[1:]]
            controller.publish(before.model_copy(update={"hand": hand, "elixir": 4.0, "timestamp": time()}))

        adb = AuthorizedPhone()
        calibration = load_calibration()
        controller = RealGameController(adb, calibration, live=True)
        before = MockGame(elixir=8).state().model_copy(update={"simulated": False})
        controller.publish(before)
        target = Position(zone="middle", x=0.5, y=0.65)
        status, message = await controller.deploy(1, target)
        assert status == "success", message
        assert adb.taps == [
            slot_center(1, calibration["slots"], before.screen_width, before.screen_height),
            map_position(target, calibration["arena"], before.screen_width, before.screen_height),
        ]

    asyncio.run(scenario())
