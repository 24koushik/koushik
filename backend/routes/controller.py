"""ADB device discovery, screen capture, phone touch, and mode switching routes."""
import asyncio
import logging
import os
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from backend.controller.adb import AdbController, RealGameController
from backend.core.engine import Engine
from backend.schemas import AdbAddress, ControllerConnect, ModeChange, TouchInput
from backend.vision.runtime import encode_png

router = APIRouter(tags=["controller"])
_LOGGER = logging.getLogger(__name__)


def check_mode(app, mode: str) -> None:
    """Enforce Live mode prerequisites before arming hardware touch input."""
    if mode == "Live":
        if app.state.vision is None:
            raise HTTPException(503, "Install the hardware dependencies to use Live input.")
        if os.getenv("ALLOW_LIVE_INPUT") != "1":
            raise HTTPException(409, "Live taps require ALLOW_LIVE_INPUT=1 and an authorized test environment.")
        if not app.state.phone_setup.reference or not app.state.vision.templates:
            raise HTTPException(409, "Teach a battle HUD reference and a card in Dry Run first.")


async def halt_controller(app) -> None:
    """Stop voice input, disarm Live touches, clear queue, and cancel the worker task."""
    engine: Engine = app.state.engine
    app.state.voice.stop()
    if isinstance(engine.game, RealGameController):
        engine.game.live = False
    engine.clear()
    worker = engine.worker
    if worker and not worker.done():
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def stop_capture(app) -> None:
    """Cancel active vision loop task and clear cached frame telemetry buffers."""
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


async def switch_phone_mode(app, mode: Literal["Dry Run", "Live"]) -> None:
    """Safely switch an already connected device between Dry Run and Live modes."""
    engine: Engine = app.state.engine
    if engine.mode != mode:
        await halt_controller(app)
        engine.mode = mode
        engine.game.live = mode == "Live"
        app.state.phone_setup.clear_frame()


@router.get("/api/frame")
def get_frame(request: Request, debug: int = 1) -> Response:
    """Serve the latest raw or debug-annotated PNG phone screenshot."""
    engine: Engine = request.app.state.engine
    if debug:
        png = engine.latest_debug_png
        if png is None and engine.latest_debug_bgr is not None:
            png = encode_png(engine.latest_debug_bgr)
            engine.latest_debug_png = png
        if png is None:
            png = engine.latest_frame_png or encode_png(engine.latest_frame_bgr)
    else:
        png = engine.latest_frame_png
        if png is None and engine.latest_frame_bgr is not None:
            png = encode_png(engine.latest_frame_bgr)
            engine.latest_frame_png = png
    if not png:
        raise HTTPException(404, "No captured frame available yet.")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/api/preview")
async def preview(request: Request, debug: int = 0) -> StreamingResponse:
    """Stream multipart JPEG video frames while connected in Dry Run or Live mode."""
    app = request.app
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
                    latest = engine.debug_version if debug else engine.preview_version
                    if latest == version or (engine.latest_debug_jpeg if debug else engine.latest_preview_jpeg) is None:
                        try:
                            await asyncio.wait_for(engine.preview_condition.wait(), timeout=5)
                        except TimeoutError:
                            pass
                        continue
            version = current_version
            yield (
                b"--phone-frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                + str(len(jpeg)).encode("ascii")
                + b"\r\n\r\n"
                + jpeg
                + b"\r\n"
            )

    return StreamingResponse(
        frames(),
        media_type="multipart/x-mixed-replace; boundary=phone-frame",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/api/devices")
async def devices(request: Request) -> dict:
    """List connected ADB devices and local microphone inputs."""
    app = request.app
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


@router.post("/api/devices/connect")
async def adb_connect(body: AdbAddress, request: Request) -> dict:
    """Connect ADB over TCP/IP to a wireless phone or local emulator port."""
    try:
        output = await request.app.state.adb.connect(body.address.strip())
    except (RuntimeError, OSError, TimeoutError) as error:
        _LOGGER.warning("ADB connect failed for %s: %s", body.address, error)
        raise HTTPException(502, "ADB wireless connect failed.") from error
    return {"message": output}


@router.post("/api/controller/touch")
async def touch_phone(body: TouchInput, request: Request) -> dict:
    """Forward calibrated mouse tap/swipe input to Android when armed in Live mode."""
    engine: Engine = request.app.state.engine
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


@router.post("/api/mode")
async def set_mode(body: ModeChange, request: Request) -> dict:
    """Switch between Simulation, Dry Run, and Live execution modes."""
    import backend.main as main_mod

    if body.mode == "Simulation":
        return await disconnect_controller(request)
    app = request.app
    async with app.state.connection_lock:
        engine: Engine = app.state.engine
        if not isinstance(engine.game, RealGameController):
            raise HTTPException(409, "Connect an ADB device before switching to Dry Run or Live.")
        check_mode(app, body.mode)
        await switch_phone_mode(app, body.mode)
        return main_mod.snapshot()


@router.post("/api/controller/connect")
async def connect_controller(body: ControllerConnect, request: Request) -> dict:
    """Attach a USB or wireless ADB device and start the live vision capture loop."""
    import backend.main as main_mod

    app = request.app
    async with app.state.connection_lock:
        check_mode(app, body.mode)
        engine: Engine = app.state.engine
        if isinstance(engine.game, RealGameController) and engine.game.adb.serial == body.serial:
            await switch_phone_mode(app, body.mode)
            return main_mod.snapshot()
        adb = AdbController(body.serial, executable=app.state.adb.executable)
        try:
            width, height = await adb.screen_size()
        except (RuntimeError, OSError, TimeoutError) as error:
            _LOGGER.warning("Failed to connect to ADB serial %s: %s", body.serial, error)
            raise HTTPException(502, "Failed to connect to ADB device.") from error
        main_mod.save_preferred_phone(body.serial, (width, height), app.state.device_models.get(body.serial))
        await halt_controller(app)
        await stop_capture(app)
        controller = RealGameController(adb, app.state.calibration, live=body.mode == "Live")
        controller.latest_state.screen_width = width
        controller.latest_state.screen_height = height
        engine.game = controller
        engine.mode = body.mode
        app.state.vision_task = asyncio.create_task(main_mod._vision_loop(app, controller))
        return main_mod.snapshot()


@router.post("/api/controller/disconnect")
async def disconnect_controller(request: Request) -> dict:
    """Disconnect the active ADB device and fall back to Simulation mode."""
    import backend.main as main_mod

    app = request.app
    async with app.state.connection_lock:
        engine: Engine = app.state.engine
        main_mod.save_preferred_phone()
        await halt_controller(app)
        await stop_capture(app)
        engine.game = app.state.mock_game
        engine.mode = "Simulation"
        return main_mod.snapshot()
