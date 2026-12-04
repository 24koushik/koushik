import asyncio
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.controller.adb import (
    AdbController,
    RealGameController,
    load_calibration,
    save_calibration,
)
from backend.core.engine import Engine
from backend.mock.game import MockGame
from backend.models import CalibrationConfig
from backend.vision.engine import VisionEngine
from backend.voice.macros import load_macros, save_macros
from backend.voice.parser import CARDS
from backend.voice.speech import FasterWhisperSpeech, VoskSpeech
from backend.voice.tts import SpokenConfirmation

ROOT = Path(__file__).resolve().parents[1]
ASSETS_CARDS = ROOT / "assets" / "cards"


async def _vision_loop(app: FastAPI):
    engine: Engine = app.state.engine
    adb: AdbController = app.state.adb
    last_tick = time.monotonic()
    while isinstance(engine.game, RealGameController):
        try:
            t0 = time.monotonic()
            png_bytes = await adb.capture()
            t1 = time.monotonic()
            engine.capture_ms = round((t1 - t0) * 1000, 1)
            engine.latest_frame_png = png_bytes

            import cv2
            import numpy as np

            arr = np.frombuffer(png_bytes, dtype=np.uint8)
            frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if frame is not None and app.state.vision is not None:
                tv0 = time.monotonic()
                state, debug_img = await asyncio.to_thread(
                    app.state.vision.analyze_with_debug, frame, match_active=True, draw=True
                )
                engine.vision_ms = round((time.monotonic() - tv0) * 1000, 1)
                engine.game.latest_state = state
                ok, encoded = cv2.imencode(".png", debug_img)
                if ok:
                    engine.latest_debug_png = encoded.tobytes()

            now = time.monotonic()
            dt = max(0.001, now - last_tick)
            engine.capture_fps = round(1.0 / dt, 1)
            last_tick = now
            engine.frame_id += 1
            engine.controller_error = None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            engine.controller_error = str(exc)
            await asyncio.sleep(0.5)
        await asyncio.sleep(0.05)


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
    app.state.calibration = load_calibration()
    app.state.vision_task = None
    try:
        app.state.vision = VisionEngine(app.state.calibration, ASSETS_CARDS)
    except Exception:
        app.state.vision = None
    try:
        yield
    finally:
        voice.stop()
        announcer.close()
        if app.state.vision_task:
            app.state.vision_task.cancel()
            await asyncio.gather(app.state.vision_task, return_exceptions=True)
        worker = engine.worker
        engine.emergency()
        if worker:
            await asyncio.gather(worker, return_exceptions=True)


app = FastAPI(title="AutoClashRoyale", lifespan=lifespan)


class Submission(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class Microphone(BaseModel):
    device: str | int | None = None
    mode: Literal["continuous", "ptt"] = "continuous"


class PushToTalk(BaseModel):
    active: bool = Field(strict=True)


class Simulation(BaseModel):
    active: bool = True
    connected: bool = True
    elixir: float = Field(default=8, ge=0, le=10)


class ControllerConnect(BaseModel):
    serial: str = Field(min_length=1)
    mode: Literal["Dry Run", "Live"] = "Dry Run"


class ModeChange(BaseModel):
    mode: Literal["Simulation", "Dry Run", "Live"]


class TtsToggle(BaseModel):
    enabled: bool


def snapshot() -> dict:
    engine: Engine = app.state.engine
    return {
        "mode": engine.mode,
        "listening": app.state.voice.listening,
        "stopped": engine.stopped,
        "state": engine.game.state().model_dump(),
        "pending": [item.model_dump() for item, _ in engine.pending],
        "current": engine.current.model_dump() if engine.current else None,
        "history": list(engine.history),
        "events": list(engine.events),
        "metrics": engine.metrics(),
        "frame_id": engine.frame_id,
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


@app.get("/api/metrics")
async def metrics():
    return app.state.engine.metrics()


@app.get("/api/calibration")
def get_calibration():
    return app.state.calibration


@app.post("/api/calibration")
def update_calibration(config: CalibrationConfig):
    saved = save_calibration(config)
    app.state.calibration = saved
    if app.state.vision is not None:
        app.state.vision.config = saved
    if isinstance(app.state.engine.game, RealGameController):
        app.state.engine.game.calibration = saved
    return saved


@app.get("/api/frame")
def get_frame(debug: int = 1):
    engine: Engine = app.state.engine
    png = engine.latest_debug_png if (debug and engine.latest_debug_png) else engine.latest_frame_png
    if not png:
        raise HTTPException(404, "No captured frame available yet.")
    return Response(content=png, media_type="image/png")


@app.get("/api/devices")
async def devices():
    try:
        adb = await app.state.adb.devices()
        adb_issue = None
    except (RuntimeError, OSError, TimeoutError) as error:
        adb, adb_issue = [], str(error)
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


@app.post("/api/commands")
async def submit(body: Submission):
    try:
        return {"commands": [cmd.model_dump() for cmd in app.state.engine.submit(body.text)]}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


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
    return snapshot()


@app.post("/api/simulation")
async def simulation(config: Simulation):
    game = app.state.mock_game
    game.active = config.active
    game.connected = config.connected
    game.elixir = float(config.elixir)
    game.last_update = time.monotonic()
    return snapshot()


@app.post("/api/mode")
async def set_mode(body: ModeChange):
    engine: Engine = app.state.engine
    if body.mode == "Simulation":
        return await disconnect_controller()
    if not isinstance(engine.game, RealGameController):
        raise HTTPException(409, "Connect an ADB device before switching to Dry Run or Live.")
    engine.mode = body.mode
    engine.game.live = body.mode == "Live"
    return snapshot()


@app.post("/api/controller/connect")
async def connect_controller(body: ControllerConnect):
    engine: Engine = app.state.engine
    adb: AdbController = app.state.adb
    adb.serial = body.serial
    try:
        w, h = await adb.screen_size()
    except Exception as error:
        raise HTTPException(502, f"Failed to connect to {body.serial}: {error}") from error

    controller = RealGameController(adb, app.state.calibration, live=body.mode == "Live")
    controller.latest_state.screen_width = w
    controller.latest_state.screen_height = h
    controller.latest_state.connected = True
    engine.game = controller
    engine.mode = body.mode
    engine.controller_error = None

    if app.state.vision_task:
        app.state.vision_task.cancel()
    app.state.vision_task = asyncio.create_task(_vision_loop(app))
    return snapshot()


@app.post("/api/controller/disconnect")
async def disconnect_controller():
    engine: Engine = app.state.engine
    if app.state.vision_task:
        app.state.vision_task.cancel()
        await asyncio.gather(app.state.vision_task, return_exceptions=True)
        app.state.vision_task = None
    engine.game = app.state.mock_game
    engine.mode = "Simulation"
    engine.vision_ms = None
    engine.capture_ms = None
    engine.capture_fps = None
    engine.controller_error = None
    return snapshot()


@app.post("/api/listening/start")
async def start_listening(body: Microphone):
    engine, voice = app.state.engine, app.state.voice
    if engine.stopped:
        raise HTTPException(409, "Resume before starting the microphone.")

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
        if accepted:
            try:
                engine.submit(text, from_voice=True)
            except ValueError as error:
                engine.emit("voice_error", message=str(error))

    try:
        voice.listen(
            os.getenv(app.state.voice_model_env),
            body.device,
            transcription,
            lambda message: engine.emit("voice_error", message=message),
            mode=body.mode,
        )
    except Exception as error:
        raise HTTPException(503, str(error)) from error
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
    return {"status": "stopping"}


@app.websocket("/ws/events")
async def events(socket: WebSocket):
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
