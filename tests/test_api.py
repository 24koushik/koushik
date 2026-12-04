from fastapi.testclient import TestClient
from unittest.mock import AsyncMock

from backend.main import app


def test_api_and_websocket_pipeline():
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        cards = client.get("/api/cards")
        assert cards.status_code == 200
        assert "Valkyrie" in cards.json()

        # Submit command
        res = client.post("/api/commands", json={"text": "Valkyrie middle, then Fireball right bridge"})
        assert res.status_code == 200
        assert len(res.json()["commands"]) == 2

        # Simulation controls
        sim = client.post("/api/simulation", json={"active": True, "connected": True, "elixir": 10})
        assert sim.status_code == 200
        assert sim.json()["state"]["simulated"] is True

        # WebSocket streams state
        with client.websocket_connect("/ws/events") as ws:
            msg = ws.receive_json()
            assert msg["mode"] == "Simulation"
            assert len(msg["state"]["hand"]) == 4

        # Emergency stop and resume
        stopped = client.post("/api/emergency-stop")
        assert stopped.status_code == 200
        assert stopped.json()["stopped"] is True

        blocked = client.post("/api/commands", json={"text": "Knight left"})
        assert blocked.status_code == 422

        resumed = client.post("/api/resume")
        assert resumed.status_code == 200
        assert resumed.json()["stopped"] is False

        # Macros, calibration, PTT, and TTS endpoints
        macros = client.get("/api/macros")
        assert macros.status_code == 200
        assert "tank push" in macros.json()

        calib = client.get("/api/calibration")
        assert calib.status_code == 200
        assert len(calib.json()["slots"]) == 4

        ptt = client.post("/api/listening/push-to-talk", json={"active": True})
        assert ptt.status_code == 409

        tts = client.post("/api/tts", json={"enabled": False})
        assert tts.status_code == 200
        assert tts.json()["enabled"] is False


def test_hardware_preview_exposes_the_raw_android_frame(monkeypatch, tmp_path):
    import cv2
    import numpy as np
    from time import sleep

    from backend.controller.adb import AdbController

    image = np.zeros((240, 108, 3), dtype=np.uint8)
    _, encoded = cv2.imencode(".png", image)
    png = encoded.tobytes()
    monkeypatch.setattr("backend.main.PREFERRED_PHONE", tmp_path / "phone.json")
    monkeypatch.delenv("ALLOW_LIVE_INPUT", raising=False)
    monkeypatch.setattr(AdbController, "screen_size", AsyncMock(return_value=(108, 240)))
    monkeypatch.setattr(AdbController, "capture", AsyncMock(return_value=png))
    tap = AsyncMock()
    monkeypatch.setattr(AdbController, "tap", tap)
    with TestClient(app) as client:
        assert client.post("/api/controller/connect", json={"serial": "test-usb", "mode": "Live"}).status_code == 409
        result = client.post("/api/controller/connect", json={"serial": "test-usb", "mode": "Dry Run"})
        assert result.status_code == 200
        for _ in range(40):
            snapshot = client.get("/api/state").json()
            if snapshot["state"]["connected"]:
                break
            sleep(0.02)
        assert snapshot["device_serial"] == "test-usb"
        assert snapshot["state"]["connected"]
        assert snapshot["frame_available"]
        assert not snapshot["state"]["match_active"]
        response = client.get("/api/frame?debug=0")
        assert response.status_code == 200
        assert response.content == png
        frozen = client.post("/api/controller/calibration-frame").json()["frame"]
        assert client.get(f"/api/controller/calibration-frame/{frozen}").content == png
        assert client.post("/api/controller/disconnect").json()["frame_available"] is False
        assert client.get("/api/frame?debug=0").status_code == 404
        assert client.get(f"/api/controller/calibration-frame/{frozen}").status_code == 404
        tap.assert_not_called()


def test_adb_network_connect_and_calibration_tools(monkeypatch, tmp_path):
    import cv2
    import numpy as np
    from time import sleep

    from backend.controller.adb import AdbController
    from backend.vision.engine import VisionEngine

    image = np.zeros((240, 108, 3), dtype=np.uint8)
    image[198:228, 22:39] = (50, 180, 240)
    image[198:213, 22:39] = (120, 30, 90)
    image[230:238, 30:70] = (220, 40, 220)  # bright magenta elixir fill
    _, encoded = cv2.imencode(".png", image)
    png = encoded.tobytes()

    monkeypatch.setattr("backend.main.PREFERRED_PHONE", tmp_path / "phone.json")
    monkeypatch.setattr("backend.controller.adb.LOCAL_CALIBRATION_PATH", tmp_path / "calibration.local.json")
    monkeypatch.setattr("backend.main.ASSETS_CARDS", tmp_path / "cards")
    monkeypatch.setattr(AdbController, "connect", AsyncMock(return_value="connected to 127.0.0.1:5555"))
    monkeypatch.setattr(AdbController, "screen_size", AsyncMock(return_value=(108, 240)))
    monkeypatch.setattr(AdbController, "capture", AsyncMock(return_value=png))

    with TestClient(app) as client:
        app.state.vision = VisionEngine(app.state.calibration, tmp_path / "cards")

        res = client.post("/api/devices/connect", json={"address": "127.0.0.1:5555"})
        assert res.status_code == 200
        assert "127.0.0.1:5555" in res.json()["message"]

        assert client.post("/api/controller/connect", json={"serial": "127.0.0.1:5555", "mode": "Dry Run"}).status_code == 200
        for _ in range(40):
            snapshot = client.get("/api/state").json()
            if snapshot["state"]["connected"] and snapshot["frame_available"]:
                break
            sleep(0.02)
        assert client.get("/api/frame?debug=1").status_code == 200

        frozen = client.post("/api/controller/calibration-frame").json()["frame"]
        sampled = client.post("/api/controller/sample-elixir", json={"frame": frozen, "x": 0.45, "y": 0.975})
        assert sampled.status_code == 200
        assert len(sampled.json()["elixir_hsv"]) == 2

        taught = client.post("/api/controller/teach", json={"frame": frozen, "slot": 1, "card": "Valkyrie"})
        assert taught.status_code == 200
        assert client.get("/api/state").json()["taught_cards"].get("Valkyrie") == 1

        deleted = client.delete("/api/controller/teach/card/Valkyrie")
        assert deleted.status_code == 200
        assert deleted.json()["removed"] == 1
        assert "Valkyrie" not in client.get("/api/state").json()["taught_cards"]

        reset = client.post("/api/calibration/reset")
        assert reset.status_code == 200
        assert client.post("/api/controller/disconnect").status_code == 200
