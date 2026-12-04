import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend.controller.adb import (
    AdbController,
    RealGameController,
    load_calibration,
    reset_calibration,
    save_calibration,
)
from backend.controller.phone_setup import PhoneSetup
from backend.core.engine import ANYWHERE_TROOPS, POCKET_MIN_Y, TERRITORY_SPELLS, Engine
from backend.core.tactics import recommend_counter_move
from backend.mock.game import MockGame
from backend.models import CalibrationConfig, EnemyThreat, Position
from backend.schemas import (
    AdbAddress,
    AutoCounterToggle,
    ControllerConnect,
    Microphone,
    ModeChange,
    NoiseFilterConfig,
    PointerUpdate,
    PushToTalk,
    SampleElixir,
    Simulation,
    Submission,
    TeachReference,
    TerritoryUpdate,
    ThreatUpdate,
    TouchInput,
    TtsToggle,
)
from backend.vision.engine import VisionEngine
from backend.vision.runtime import encode_png as _encode_png, process_phone_frame, vision_loop as _vision_loop
from backend.voice.macros import load_macros, save_macros
from backend.voice.parser import CARDS, CONTROL, ZONES, grid_to_xy, normalize
from backend.voice.speech import FasterWhisperSpeech, VoskSpeech
from backend.voice.tts import SpokenConfirmation

ROOT = Path(__file__).resolve().parents[1]
ASSETS_CARDS = ROOT / "assets" / "cards"
PREFERRED_PHONE = ROOT / "data" / "phone.local.json"
_LOGGER = logging.getLogger(__name__)
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _is_allowed_origin(origin: str | None) -> bool:
    """Permit missing Origin (non-browser clients) or loopback same-machine browser origins."""
    if not origin:
        return True
    parsed = urlparse(origin)
    return parsed.scheme in {"http", "https"} and (parsed.hostname or "").lower() in _LOCAL_HOSTS


def save_preferred_phone(serial=None, size=None, model=None):
    """Atomically store the last connected ADB device preferences without following symlinks."""
    if PREFERRED_PHONE.is_symlink():
        raise RuntimeError("Refusing to write phone preferences through a symbolic link.")
    settings = {"serial": serial, "size": size, "model": model}
    temp = PREFERRED_PHONE.with_suffix(".tmp")
    temp.write_text(json.dumps(settings), encoding="utf-8")
    temp.replace(PREFERRED_PHONE)


def _find_vosk_model() -> str | None:
    configured = os.getenv("VOSK_MODEL")
    if configured:
        return configured
    for base in (ROOT / "assets" / "models", ROOT.parent / "controller-models"):
        if base.is_dir():
            if (base / "am" / "final.mdl").is_file():
                return str(base)
            for candidate in sorted(base.iterdir()):
                if candidate.is_dir() and (candidate / "am" / "final.mdl").is_file():
                    return str(candidate)
    return None


def _apply_calibration(saved: dict) -> dict:
    """Propagate validated calibration settings to app state, vision, and hardware controller."""
    app.state.calibration = saved
    if app.state.vision is not None:
        app.state.vision.config = saved
        app.state.vision.elixir_history.clear()
    if isinstance(app.state.engine.game, RealGameController):
        app.state.engine.game.calibration = saved
    return saved


@asynccontextmanager
async def lifespan(app: FastAPI):
    use_whisper = os.getenv("SPEECH_ENGINE") == "faster-whisper"
    voice = FasterWhisperSpeech() if use_whisper else VoskSpeech()
    app.state.voice_model_env = "FASTER_WHISPER_MODEL" if use_whisper else "VOSK_MODEL"
    announcer = SpokenConfirmation()
    mock_game = MockGame()
    engine = Engine(mock_game)
    engine.stop_listening = voice.stop
    engine.announce = announcer.speak
    app.state.mock_game = mock_game
    app.state.engine = engine
    app.state.voice = voice
    app.state.announcer = announcer
    app.state.adb = AdbController()
    app.state.device_models = {}
    app.state.calibration = load_calibration()
    app.state.phone_setup = PhoneSetup(ROOT / "assets" / "screenshots" / "battle-reference.json")
    app.state.vision_lock = asyncio.Lock()
    app.state.connection_lock = asyncio.Lock()
    app.state.vision_task = None
    app.state.shutting_down = False
    app.state.territory_override = {"left": False, "right": False}
    try:
        app.state.vision = VisionEngine(app.state.calibration, ASSETS_CARDS)
    except Exception:
        app.state.vision = None
    if PREFERRED_PHONE.is_file() and app.state.adb.is_installed():
        try:
            settings = json.loads(PREFERRED_PHONE.read_text(encoding="utf-8"))
            serial = settings.get("serial")
            if serial:
                width, height = settings["size"]
                controller = RealGameController(AdbController(serial), app.state.calibration)
                controller.latest_state.screen_width = width
                controller.latest_state.screen_height = height
                app.state.device_models[serial] = settings.get("model")
                engine.game = controller
                engine.mode = "Dry Run"
                app.state.vision_task = asyncio.create_task(_vision_loop(app, controller))
        except (OSError, TypeError, ValueError, KeyError):
            pass
    try:
        yield
    finally:
        app.state.shutting_down = True
        voice.stop()
        announcer.close()
        async with engine.preview_condition:
            engine.preview_condition.notify_all()
        if app.state.vision_task:
            app.state.vision_task.cancel()
            await asyncio.gather(app.state.vision_task, return_exceptions=True)
        worker = engine.worker
        engine.emergency()
        if worker:
            await asyncio.gather(worker, return_exceptions=True)


app = FastAPI(title="AutoClashRoyale", lifespan=lifespan)


@app.middleware("http")
async def _security_headers(request, call_next):
    """Enforce same-origin state mutations and attach browser security headers."""
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not _is_allowed_origin(request.headers.get("origin")):
        return JSONResponse({"detail": "Cross-origin state mutation forbidden."}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), payment=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data: blob:; connect-src 'self' ws: wss:; "
        "object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
    )
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def snapshot() -> dict:
    engine: Engine = app.state.engine
    game_state = engine.game.state()
    return {
        "mode": engine.mode,
        "listening": app.state.voice.listening,
        "stopped": engine.stopped,
        "state": game_state.model_dump(),
        "ai_suggestion": recommend_counter_move(game_state),
        "auto_counter": engine.auto_counter,
        "pending": [item.model_dump() for item, _ in engine.pending],
        "current": engine.current.model_dump() if engine.current else None,
        "history": list(engine.history),
        "events": list(engine.events),
        "metrics": engine.metrics(),
        "frame_id": engine.frame_id,
        "frame_available": (
            engine.latest_frame_png is not None
            or engine.latest_frame_bgr is not None
            or engine.latest_preview_jpeg is not None
        ),
        "preview_video": engine.latest_preview_jpeg is not None,
        "capture_source": engine.capture_source,
        "device_serial": engine.game.adb.serial if isinstance(engine.game, RealGameController) else None,
        "device_model": app.state.device_models.get(engine.game.adb.serial) if isinstance(engine.game, RealGameController) else None,
        "vision_available": app.state.vision is not None,
        "live_input_enabled": os.getenv("ALLOW_LIVE_INPUT") == "1",
        "calibration": app.state.calibration,
        "battle_reference": app.state.phone_setup.reference["bounds"] if app.state.phone_setup.reference else None,
        "taught_cards": app.state.vision.template_counts() if app.state.vision else {},
        "mic_level": engine.mic_level,
        "speech_engine": "Faster-Whisper" if app.state.voice_model_env == "FASTER_WHISPER_MODEL" else "Vosk",
        "tts_enabled": bool(app.state.announcer.enabled),
        "wait_remaining_s": engine.wait_remaining_s(),
        "wait_timeout_s": engine.wait_timeout_s,
        "adb_installed": app.state.adb.is_installed(),
        "territory_rules": {
            "pocket_min_y": POCKET_MIN_Y,
            "anywhere_troops": sorted(ANYWHERE_TROOPS),
            "territory_spells": sorted(TERRITORY_SPELLS),
        },
        "vision_ms": engine.vision_ms,
        "capture_ms": engine.capture_ms,
        "capture_fps": engine.capture_fps,
        "controller_error": engine.controller_error,
    }


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": app.state.engine.mode}


@app.get("/api/state")
async def state():
    return snapshot()


@app.get("/api/cards")
def cards():
    return CARDS


@app.get("/api/macros")
def macros():
    return load_macros()


@app.post("/api/macros")
def update_macros(macros: dict[str, str]):
    try:
        return save_macros(macros)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except OSError as error:
        raise HTTPException(503, "Could not save the macro map.") from error


@app.post("/api/tts")
def toggle_tts(body: TtsToggle):
    app.state.announcer.enabled = body.enabled
    return {"enabled": app.state.announcer.enabled}


@app.post("/api/listening/noise-filter")
def set_noise_filter(body: NoiseFilterConfig):
    voice = app.state.voice
    if hasattr(voice, "noise_gate_enabled"):
        voice.noise_gate_enabled = body.noise_gate
    app.state.require_wake_word = body.require_wake_word
    return {"noise_gate": body.noise_gate, "require_wake_word": body.require_wake_word}


@app.get("/api/metrics")
async def metrics():
    return app.state.engine.metrics()


@app.get("/api/calibration")
def get_calibration():
    return app.state.calibration


@app.post("/api/calibration")
async def update_calibration(config: CalibrationConfig):
    if app.state.engine.mode == "Live":
        raise HTTPException(409, "Switch to Dry Run before changing phone calibration.")
    async with app.state.vision_lock:
        try:
            saved = save_calibration(config)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return _apply_calibration(saved)


@app.post("/api/calibration/reset")
async def reset_phone_calibration():
    if app.state.engine.mode == "Live":
        raise HTTPException(409, "Switch to Dry Run before changing phone calibration.")
    async with app.state.vision_lock:
        return _apply_calibration(reset_calibration())


@app.post("/api/controller/calibration-frame")
async def freeze_phone_frame():
    engine = app.state.engine
    if app.state.vision is None:
        raise HTTPException(503, "Install the hardware dependencies to calibrate the phone.")
    png = engine.latest_frame_png or _encode_png(engine.latest_frame_bgr)
    if engine.mode != "Dry Run" or not engine.game.state().connected or not png:
        raise HTTPException(409, "Connect the phone in Dry Run and wait for its screen.")
    setup = app.state.phone_setup
    try:
        revision = setup.freeze(png)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {"frame": revision}


@app.get("/api/controller/calibration-frame/{revision}")
async def frozen_phone_frame(revision: int):
    setup = app.state.phone_setup
    if revision != setup.revision or not setup.frozen_png:
        raise HTTPException(404, "Capture a new calibration frame.")
    return Response(content=setup.frozen_png, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/controller/teach")
async def teach_phone(body: TeachReference):
    setup = app.state.phone_setup
    engine = app.state.engine
    async with app.state.vision_lock:
        if engine.mode != "Dry Run" or body.frame != setup.revision or setup.frozen is None:
            raise HTTPException(409, "Capture a new calibration frame in Dry Run.")
        try:
            if body.bounds is not None and body.slot is None and body.card is None:
                l, t, r, b = body.bounds
                if not (0 <= l < r <= 1 and 0 <= t < b <= 1):
                    raise ValueError("Select a valid battle HUD box.")
                setup.teach_match(body.bounds)
            elif body.slot is not None and body.card in CARDS and body.bounds is None:
                name = f"phone-{uuid4().hex}.png"
                app.state.vision.register_template(setup.frozen, body.slot, body.card, name)
            else:
                raise ValueError("Select a battle HUD box or choose a card and slot.")
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
    return {"saved": True}


@app.post("/api/controller/sample-elixir")
async def sample_elixir_color(body: SampleElixir):
    setup = app.state.phone_setup
    engine = app.state.engine
    async with app.state.vision_lock:
        if engine.mode != "Dry Run" or body.frame != setup.revision or setup.frozen is None:
            raise HTTPException(409, "Capture a new calibration frame in Dry Run.")
        try:
            hsv_range = setup.sample_elixir_hsv(setup.frozen, body.x, body.y)
            config = CalibrationConfig(**{**app.state.calibration, "elixir_hsv": hsv_range})
            saved = save_calibration(config)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return _apply_calibration(saved)


@app.delete("/api/controller/teach/card/{card_name}")
async def delete_taught_card(card_name: str):
    if app.state.engine.mode == "Live":
        raise HTTPException(409, "Switch to Dry Run before modifying card templates.")
    if app.state.vision is None:
        raise HTTPException(503, "Vision engine unavailable.")
    async with app.state.vision_lock:
        try:
            removed = app.state.vision.delete_templates(card_name)
        except ValueError as error:
            raise HTTPException(404, str(error)) from error
    return {"removed": removed}


@app.delete("/api/controller/teach/battle-reference")
async def delete_battle_reference():
    if app.state.engine.mode == "Live":
        raise HTTPException(409, "Switch to Dry Run before modifying the battle HUD reference.")
    async with app.state.vision_lock:
        app.state.phone_setup.clear_reference()
    return {"cleared": True}


@app.get("/api/frame")
def get_frame(debug: int = 1):
    engine: Engine = app.state.engine
    if debug:
        png = engine.latest_debug_png
        if png is None and engine.latest_debug_bgr is not None:
            png = _encode_png(engine.latest_debug_bgr)
            engine.latest_debug_png = png
        if png is None:
            png = engine.latest_frame_png or _encode_png(engine.latest_frame_bgr)
    else:
        png = engine.latest_frame_png
        if png is None and engine.latest_frame_bgr is not None:
            png = _encode_png(engine.latest_frame_bgr)
            engine.latest_frame_png = png
    if not png:
        raise HTTPException(404, "No captured frame available yet.")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/preview")
async def preview(debug: int = 0):
    engine: Engine = app.state.engine

    async def frames():
        version = -1
        while not app.state.shutting_down and engine.mode != "Simulation":
            current_version = engine.debug_version if debug else engine.preview_version
            jpeg = engine.latest_debug_jpeg if debug else engine.latest_preview_jpeg
            if current_version == version or jpeg is None:
                async with engine.preview_condition:
                    if app.state.shutting_down or engine.mode == "Simulation":
                        break
                    current_version = engine.debug_version if debug else engine.preview_version
                    jpeg = engine.latest_debug_jpeg if debug else engine.latest_preview_jpeg
                    if current_version == version or jpeg is None:
                        try:
                            await asyncio.wait_for(engine.preview_condition.wait(), timeout=2.0)
                        except TimeoutError:
                            pass
                        continue
            version = current_version
            yield (b"--phone-frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                   + str(len(jpeg)).encode("ascii") + b"\r\n\r\n" + jpeg + b"\r\n")

    return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=phone-frame",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.get("/api/devices")
async def devices():
    try:
        adb = await app.state.adb.devices()
        app.state.device_models = {item["serial"]: item["model"] for item in adb}
        adb_issue = None
    except (RuntimeError, OSError, TimeoutError) as error:
        _LOGGER.warning("Failed to list ADB devices: %s", error)
        adb, adb_issue = [], "Unable to query ADB devices."
    try:
        import sounddevice as sd

        inputs = await asyncio.to_thread(sd.query_devices)
        microphones = [
            {"id": index, "name": item["name"]}
            for index, item in enumerate(inputs)
            if item["max_input_channels"] > 0
        ]
    except (ImportError, OSError, RuntimeError):
        microphones = []
    return {"adb": adb, "adb_issue": adb_issue, "microphones": microphones}


@app.post("/api/devices/connect")
async def adb_connect(body: AdbAddress):
    try:
        output = await app.state.adb.connect(body.address.strip())
    except (RuntimeError, OSError, TimeoutError) as error:
        _LOGGER.warning("ADB connect failed for %s: %s", body.address, error)
        raise HTTPException(502, "ADB wireless connect failed.") from error
    return {"message": output}


@app.post("/api/commands")
async def submit(body: Submission):
    if app.state.connection_lock.locked():
        raise HTTPException(409, "Wait for the phone mode to finish changing.")
    try:
        return {"commands": [cmd.model_dump() for cmd in app.state.engine.submit(body.text, pointer=body.pointer)]}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/api/pointer")
async def update_pointer(body: PointerUpdate):
    app.state.engine.pointer_position = Position(zone=body.zone or "pointer", x=body.x, y=body.y)
    return {"pointer": app.state.engine.pointer_position.model_dump()}


@app.post("/api/controller/touch")
async def touch_phone(body: TouchInput):
    engine: Engine = app.state.engine
    if not isinstance(engine.game, RealGameController):
        raise HTTPException(409, "Connect an Android phone or emulator before using mouse touch.")
    st = engine.game.state()
    if not st.connected:
        raise HTTPException(409, "Wait for the phone screen to connect.")
    px = round(body.x * max(1, st.screen_width - 1))
    py = round(body.y * max(1, st.screen_height - 1))
    if body.action == "swipe":
        if body.x2 is None or body.y2 is None:
            raise HTTPException(422, "Swipe requires end coordinates x2 and y2.")
        px2 = round(body.x2 * max(1, st.screen_width - 1))
        py2 = round(body.y2 * max(1, st.screen_height - 1))
    else:
        px2 = py2 = None

    if engine.mode != "Live":
        msg = (
            f"Dry Run: would swipe ({px},{py}) -> ({px2},{py2})"
            if body.action == "swipe"
            else f"Dry Run: would tap phone ({px},{py})"
        )
        engine.emit("touch", action=body.action, x=px, y=py, x2=px2, y2=py2, live=False, message=msg)
        return {"executed": False, "mode": engine.mode, "x": px, "y": py, "x2": px2, "y2": py2, "message": msg}

    if os.getenv("ALLOW_LIVE_INPUT") != "1":
        raise HTTPException(409, "Live touch requires ALLOW_LIVE_INPUT=1.")
    try:
        if body.action == "swipe":
            await engine.game.adb.swipe(px, py, px2, py2, body.duration_ms)
            msg = f"Swiped ({px},{py}) -> ({px2},{py2}) on phone"
        else:
            await engine.game.adb.tap(px, py)
            msg = f"Tapped ({px},{py}) on phone"
    except (RuntimeError, OSError, TimeoutError) as error:
        _LOGGER.warning("ADB touch execution failed: %s", error)
        raise HTTPException(502, "ADB touch command failed.") from error
    engine.emit("touch", action=body.action, x=px, y=py, x2=px2, y2=py2, live=True, message=msg)
    return {"executed": True, "mode": "Live", "x": px, "y": py, "x2": px2, "y2": py2, "message": msg}


@app.post("/api/queue/clear")
async def clear():
    app.state.engine.clear()
    return snapshot()


@app.post("/api/emergency-stop")
async def stop():
    app.state.voice.stop()
    app.state.engine.emergency()
    return snapshot()


@app.post("/api/resume")
async def resume():
    app.state.engine.stopped = False
    app.state.engine.emit("resumed", message="Controller resumed.")
    return snapshot()


@app.post("/api/simulation")
async def simulation(config: Simulation):
    game = app.state.mock_game
    game.active = config.active
    game.connected = config.connected
    game.elixir = float(config.elixir)
    if config.enemy_left_destroyed is not None:
        game.enemy_left_destroyed = config.enemy_left_destroyed
    if config.enemy_right_destroyed is not None:
        game.enemy_right_destroyed = config.enemy_right_destroyed
    game.last_update = time.monotonic()
    return snapshot()


@app.post("/api/territory")
async def update_territory(body: TerritoryUpdate):
    engine: Engine = app.state.engine
    if isinstance(engine.game, RealGameController):
        override = app.state.territory_override
        if body.enemy_left_destroyed is not None:
            override["left"] = body.enemy_left_destroyed
        if body.enemy_right_destroyed is not None:
            override["right"] = body.enemy_right_destroyed
        st = engine.game.latest_state
        engine.game.publish(st.model_copy(update={
            "enemy_left_destroyed": override["left"],
            "enemy_right_destroyed": override["right"],
        }), engine.game.slot_images)
    else:
        game = app.state.mock_game
        if body.enemy_left_destroyed is not None:
            game.enemy_left_destroyed = body.enemy_left_destroyed
        if body.enemy_right_destroyed is not None:
            game.enemy_right_destroyed = body.enemy_right_destroyed
    engine.emit(
        "vision",
        source="territory",
        enemy_left_destroyed=bool(engine.game.state().enemy_left_destroyed),
        enemy_right_destroyed=bool(engine.game.state().enemy_right_destroyed),
    )
    return snapshot()


@app.post("/api/threats")
async def update_threats(body: ThreatUpdate):
    engine: Engine = app.state.engine
    threats: list[EnemyThreat] = []
    for raw_zone in body.zones[:4]:
        z = raw_zone.strip().upper()
        try:
            x, y = grid_to_xy(z)
        except ValueError as err:
            raise HTTPException(422, f"Invalid threat grid cell: {raw_zone}") from err
        lane = "left" if x < 0.42 else "right" if x > 0.58 else "center"
        severity = "high" if y >= 0.50 else "medium" if y >= 0.30 else "low"
        threats.append(EnemyThreat(zone=z, x=x, y=y, lane=lane, severity=severity))
    if isinstance(engine.game, RealGameController):
        st = engine.game.latest_state
        updated = st.model_copy(update={"enemy_threats": threats})
        engine.game.publish(updated, engine.game.slot_images)
        engine.maybe_auto_counter(updated)
    else:
        app.state.mock_game.enemy_threats = threats
        engine.maybe_auto_counter(app.state.mock_game.state())
    engine.emit("vision", source="threats", count=len(threats))
    return snapshot()


@app.post("/api/ai/execute")
async def ai_execute():
    engine: Engine = app.state.engine
    if app.state.connection_lock.locked():
        raise HTTPException(409, "Wait for the phone mode to finish changing.")
    try:
        cmds = engine.submit_ai_move()
        return {"commands": [cmd.model_dump() for cmd in cmds], "state": snapshot()}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/api/ai/auto")
async def ai_auto_toggle(body: AutoCounterToggle):
    engine: Engine = app.state.engine
    if body.enabled and engine.stopped:
        raise HTTPException(409, "Resume before enabling Auto-Counter.")
    engine.auto_counter = body.enabled
    if body.enabled:
        engine.maybe_auto_counter()
    return snapshot()


@app.post("/api/mode")
async def set_mode(body: ModeChange):
    if body.mode == "Simulation":
        return await disconnect_controller()
    async with app.state.connection_lock:
        engine: Engine = app.state.engine
        if not isinstance(engine.game, RealGameController):
            raise HTTPException(409, "Connect an ADB device before switching to Dry Run or Live.")
        check_mode(body.mode)
        await switch_phone_mode(body.mode)
        return snapshot()


async def switch_phone_mode(mode: Literal["Dry Run", "Live"]):
    engine: Engine = app.state.engine
    if engine.mode != mode:
        await halt_controller()
        engine.mode = mode
        engine.game.live = mode == "Live"
        app.state.phone_setup.clear_frame()


def check_mode(mode: str):
    if mode == "Live":
        if app.state.vision is None:
            raise HTTPException(503, "Install the hardware dependencies to use Live input.")
        if os.getenv("ALLOW_LIVE_INPUT") != "1":
            raise HTTPException(409, "Live taps require ALLOW_LIVE_INPUT=1 and an authorized test environment.")
        if not app.state.phone_setup.reference or not app.state.vision.templates:
            raise HTTPException(409, "Teach a battle HUD reference and a card in Dry Run first.")


async def halt_controller():
    engine: Engine = app.state.engine
    app.state.voice.stop()
    if isinstance(engine.game, RealGameController):
        engine.game.live = False
    engine.clear()
    worker = engine.worker
    if worker and not worker.done():
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def stop_capture():
    task = app.state.vision_task
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        app.state.vision_task = None
    engine: Engine = app.state.engine
    engine.latest_frame_png = engine.latest_debug_png = None
    engine.latest_frame_bgr = engine.latest_debug_bgr = None
    engine.latest_preview_jpeg = engine.latest_debug_jpeg = None
    engine.capture_source = None
    engine.vision_ms = engine.capture_ms = engine.capture_fps = None
    engine.controller_error = None
    app.state.phone_setup.clear_frame()
    async with engine.preview_condition:
        engine.preview_condition.notify_all()


@app.post("/api/controller/connect")
async def connect_controller(body: ControllerConnect):
    async with app.state.connection_lock:
        check_mode(body.mode)
        engine: Engine = app.state.engine
        if isinstance(engine.game, RealGameController) and engine.game.adb.serial == body.serial:
            await switch_phone_mode(body.mode)
            return snapshot()
        adb = AdbController(body.serial, executable=app.state.adb.executable)
        try:
            w, h = await adb.screen_size()
        except (RuntimeError, OSError, TimeoutError) as error:
            _LOGGER.warning("Failed to connect to ADB serial %s: %s", body.serial, error)
            raise HTTPException(502, "Failed to connect to ADB device.") from error
        save_preferred_phone(body.serial, (w, h), app.state.device_models.get(body.serial))
        await halt_controller()
        await stop_capture()
        controller = RealGameController(adb, app.state.calibration, live=body.mode == "Live")
        controller.latest_state.screen_width = w
        controller.latest_state.screen_height = h
        engine.game = controller
        engine.mode = body.mode
        app.state.vision_task = asyncio.create_task(_vision_loop(app, controller))
        return snapshot()


@app.post("/api/controller/disconnect")
async def disconnect_controller():
    async with app.state.connection_lock:
        engine: Engine = app.state.engine
        save_preferred_phone()
        await halt_controller()
        await stop_capture()
        engine.game = app.state.mock_game
        engine.mode = "Simulation"
        return snapshot()


def _build_voice_callback(engine: Engine, voice):
    """Build callback translating live speech transcripts into validated engine submissions."""
    def transcription(text, final, accepted, confidence, latency):
        if not voice.listening or engine.stopped:
            return
        if final:
            engine.speech_latencies.append(latency)
        engine.emit(
            "transcription",
            text=text,
            final=final,
            confidence=confidence,
            latency_ms=latency,
        )
        if not accepted:
            return
        if getattr(app.state, "require_wake_word", False):
            norm = normalize(text)
            wake_prefixes = ("drop ", "play ", "deploy ", "place ", "put ")
            if norm not in CONTROL and not norm.startswith(wake_prefixes):
                return
        try:
            engine.submit(text, from_voice=True, speech_latency_ms=latency)
        except ValueError as error:
            if len(text.split()) >= 2:
                engine.emit("voice_error", message=str(error))

    return transcription


@app.post("/api/listening/start")
async def start_listening(body: Microphone):
    engine, voice = app.state.engine, app.state.voice
    if app.state.connection_lock.locked():
        raise HTTPException(409, "Wait for the phone mode to finish changing.")
    if engine.stopped:
        raise HTTPException(409, "Resume before starting the microphone.")

    try:
        model_path = os.getenv(app.state.voice_model_env)
        if not model_path and app.state.voice_model_env == "VOSK_MODEL":
            model_path = _find_vosk_model()
        voice.on_level = lambda level: setattr(engine, "mic_level", level)
        voice.listen(
            model_path,
            body.device,
            _build_voice_callback(engine, voice),
            lambda message: engine.emit("voice_error", message=message),
            mode=body.mode,
        )
    except Exception as error:
        _LOGGER.warning("Speech engine startup failed: %s", error)
        raise HTTPException(503, "Speech recognition engine could not start.") from error
    return {"status": "starting"}


@app.post("/api/listening/push-to-talk")
async def push_to_talk(body: PushToTalk):
    try:
        app.state.voice.set_push_to_talk(body.active)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {"active": body.active}


@app.post("/api/listening/stop")
async def stop_listening():
    app.state.voice.stop()
    app.state.engine.mic_level = 0
    return {"status": "stopping"}


@app.websocket("/ws/events")
async def events(socket: WebSocket):
    if not _is_allowed_origin(socket.headers.get("origin")):
        await socket.close(code=1008)
        return
    await socket.accept()
    try:
        while True:
            await socket.send_json(snapshot())
            try:
                message = await asyncio.wait_for(socket.receive(), timeout=0.25)
                if message["type"] == "websocket.disconnect":
                    return
            except TimeoutError:
                pass
    except (WebSocketDisconnect, OSError):
        return


app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="dashboard")
