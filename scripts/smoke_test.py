"""End-to-end smoke test of the mock pipeline over HTTP + WebSocket."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.main import app


def main():
    with TestClient(app) as client:
        client.post("/api/controller/disconnect")
        assert client.get("/api/health").json()["status"] == "ok"
        res = client.post("/api/commands", json={"text": "Valkyrie middle, then Fireball right bridge"})
        assert res.status_code == 200, res.text
        cmds = res.json()["commands"]
        assert len(cmds) == 2

        with client.websocket_connect("/ws/events") as ws:
            payload = ws.receive_json()
            assert payload["mode"] == "Simulation"
            assert len(payload["state"]["hand"]) == 4

        stop = client.post("/api/emergency-stop")
        assert stop.status_code == 200
        assert stop.json()["stopped"] is True
        print("Smoke test PASSED!")


if __name__ == "__main__":
    main()
