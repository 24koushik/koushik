"""Security, input validation, accessibility, and tactical invariant tests."""
from pathlib import Path
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest

from backend.core.tactics import recommend_counter_move
from backend.main import app
from backend.models import EnemyThreat, GameState, HandCard
from backend.vision.engine import VisionEngine


def test_security_headers_and_no_store_present():
    with TestClient(app) as client:
        html_res = client.get("/")
        assert html_res.status_code == 200
        assert html_res.headers.get("X-Content-Type-Options") == "nosniff"
        assert html_res.headers.get("X-Frame-Options") == "DENY"
        assert html_res.headers.get("Referrer-Policy") == "no-referrer"
        csp = html_res.headers.get("Content-Security-Policy", "")
        assert "default-src 'self'" in csp
        assert "frame-ancestors 'none'" in csp

        for path in ("/api/health", "/api/state"):
            api_res = client.get(path)
            assert api_res.status_code == 200
            assert api_res.headers.get("Cache-Control") == "no-store"


def test_cross_origin_csrf_and_websocket_blocked():
    with TestClient(app) as client:
        csrf_res = client.post(
            "/api/commands",
            json={"text": "Valkyrie E3"},
            headers={"Origin": "https://evil.example.com"},
        )
        assert csrf_res.status_code == 403

        same_res = client.post(
            "/api/commands",
            json={"text": "Valkyrie E3"},
            headers={"Origin": "http://127.0.0.1:8000"},
        )
        assert same_res.status_code == 200

        with pytest.raises(Exception):
            with client.websocket_connect("/ws/events", headers={"Origin": "https://evil.example.com"}):
                pass


def test_schema_forbids_extra_fields_and_flag_injection():
    with TestClient(app) as client:
        assert client.post("/api/pointer", json={"x": 0.5, "y": 0.5, "extra": 1}).status_code == 422

        for bad_serial in ("--help", "-s foo", "bad;rm", "device name", "../escape"):
            res = client.post("/api/controller/connect", json={"serial": bad_serial, "mode": "Dry Run"})
            assert res.status_code == 422

        for bad_addr in ("-help", "127.0.0.1 && dir", "host with spaces", "127.0.0.1:99999"):
            res = client.post("/api/devices/connect", json={"address": bad_addr})
            assert res.status_code == 422


def test_error_responses_do_not_leak_internal_details(monkeypatch, tmp_path):
    from backend.controller.adb import AdbController
    from backend.utils import atomic_write_json

    monkeypatch.setattr(
        AdbController,
        "connect",
        AsyncMock(side_effect=OSError("/internal/secret/path failure")),
    )
    with TestClient(app) as client:
        res = client.post("/api/devices/connect", json={"address": "127.0.0.1:5555"})
        assert res.status_code == 502
        assert "/internal/secret/path" not in res.text
        host_res = client.get("/api/health", headers={"Host": "evil.example.com"})
        assert host_res.status_code == 400

    out = tmp_path / "safe.json"
    atomic_write_json(out, {"ok": True}, indent=2)
    assert out.is_file()


def test_coordinate_and_template_path_safety(tmp_path):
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


def test_tactical_counter_variants():
    base_hand = [
        HandCard(slot=1, card="Valkyrie", cost=4, confidence=0.95),
        HandCard(slot=2, card="Cannon", cost=3, confidence=0.95),
        HandCard(slot=3, card="Miner", cost=3, confidence=0.95),
        HandCard(slot=4, card="Arrows", cost=3, confidence=0.95),
    ]
    defend_state = GameState(
        timestamp=1.0,
        connected=True,
        match_active=True,
        elixir=3.0,
        elixir_confidence=1.0,
        screen_width=1080,
        screen_height=2400,
        hand=base_hand,
        enemy_threats=[EnemyThreat(zone="E6", x=0.84, y=0.58, lane="right", severity="high")],
    )
    move = recommend_counter_move(defend_state)
    assert move is not None
    assert move["card"] == "Cannon"
    assert abs(move["x"] - 0.44) <= 0.02 and move["y"] == 0.70

    pocket_state = defend_state.model_copy(update={
        "elixir": 5.0,
        "enemy_left_destroyed": True,
        "enemy_threats": [EnemyThreat(zone="B5", x=0.82, y=0.20, lane="right", severity="low")],
    })
    pocket_move = recommend_counter_move(pocket_state)
    assert pocket_move is not None

    proactive_state = defend_state.model_copy(update={"elixir": 9.5, "enemy_threats": []})
    proactive = recommend_counter_move(proactive_state)
    assert proactive is not None and proactive["card"] == "Miner"


def test_frontend_wcag_accessibility_contract():
    root = Path(__file__).resolve().parents[1] / "frontend"
    html = (root / "index.html").read_text(encoding="utf-8")
    css = (root / "style.css").read_text(encoding="utf-8")
    js = (root / "app.js").read_text(encoding="utf-8")

    for required in (
        'class="skip-link"',
        'id="sr-status"',
        'aria-controls="panel-play"',
        'aria-labelledby="tab-play"',
        'aria-modal="true"',
        'aria-label="Elixir bar (0 to 10)"',
        'aria-label="Microphone input level"',
        '<button type="button" class="tower enemy left-t"',
        'for="device"',
        'for="teach-name"',
    ):
        assert required in html

    for required_css in (
        ":focus-visible",
        "@media (prefers-reduced-motion: reduce)",
        "@media (prefers-contrast: more)",
        ".skip-link",
        ".sr-only",
        "#0369a1",
        "#047857",
    ):
        assert required_css in css

    for required_js in ("ArrowRight", "ArrowLeft", "aria-valuetext", "announce(", "liveModalTrigger"):
        assert required_js in js
    assert "confirm(" not in js
    assert "innerHTML" not in js
