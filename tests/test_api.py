from fastapi.testclient import TestClient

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
        assert ptt.status_code == 200
        assert ptt.json()["ptt_active"] is True

        tts = client.post("/api/tts", json={"enabled": False})
        assert tts.status_code == 200
        assert tts.json()["enabled"] is False
