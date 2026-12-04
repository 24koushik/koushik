"""Security, input validation, and architectural invariant tests."""
from fastapi.testclient import TestClient

from backend.core.tactics import recommend_counter_move
from backend.main import app
from backend.models import EnemyThreat, GameState, HandCard


def test_security_headers_present_on_http_responses():
    with TestClient(app) as client:
        for path in ("/", "/api/health", "/api/state"):
            res = client.get(path)
            assert res.status_code == 200
            assert res.headers.get("X-Content-Type-Options") == "nosniff"
            assert res.headers.get("X-Frame-Options") == "DENY"
            assert res.headers.get("Referrer-Policy") == "no-referrer"
            csp = res.headers.get("Content-Security-Policy", "")
            assert "default-src 'self'" in csp
            assert "frame-ancestors 'none'" in csp


def test_adb_serial_and_address_reject_flag_injection():
    with TestClient(app) as client:
        for bad_serial in ("--help", "-s foo", "bad;rm", "device name", "../escape"):
            res = client.post("/api/controller/connect", json={"serial": bad_serial, "mode": "Dry Run"})
            assert res.status_code == 422

        for bad_addr in ("-help", "127.0.0.1 && dir", "host with spaces"):
            res = client.post("/api/devices/connect", json={"address": bad_addr})
            assert res.status_code == 422


def test_coordinate_and_template_path_safety(tmp_path):
    from pathlib import Path
    import pytest
    from backend.vision.engine import VisionEngine

    engine = VisionEngine({}, tmp_path)
    with pytest.raises(ValueError):
        engine.delete_templates("..")

    with TestClient(app) as client:
        assert client.post("/api/pointer", json={"x": -0.1, "y": 0.5}).status_code == 422
        assert client.post("/api/controller/touch", json={"action": "tap", "x": 1.2, "y": 0.5}).status_code == 422
        assert client.post("/api/controller/teach", json={"frame": 1, "slot": 1, "card": "../Valkyrie"}).status_code == 422
        assert client.delete("/api/controller/teach/card/..secret").status_code == 404


def test_macro_count_limit_enforced():
    with TestClient(app) as client:
        oversized = {f"macro_{i}": "Valkyrie E3" for i in range(65)}
        res = client.post("/api/macros", json=oversized)
        assert res.status_code == 422


def test_tactical_counter_move_respects_elixir_and_34_pull():
    state = GameState(
        timestamp=1.0,
        connected=True,
        match_active=True,
        elixir=3.0,
        elixir_confidence=1.0,
        screen_width=1080,
        screen_height=2400,
        hand=[
            HandCard(slot=1, card="Valkyrie", cost=4, confidence=0.95),
            HandCard(slot=2, card="Cannon", cost=3, confidence=0.95),
            HandCard(slot=3, card="Musketeer", cost=4, confidence=0.95),
            HandCard(slot=4, card="Arrows", cost=3, confidence=0.95),
        ],
        enemy_threats=[EnemyThreat(zone="E6", x=0.84, y=0.58, lane="right", severity="high")],
    )
    move = recommend_counter_move(state)
    assert move is not None
    assert move["card"] == "Cannon"
    assert abs(move["x"] - 0.44) <= 0.02
    assert move["y"] == 0.70
