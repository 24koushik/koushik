"""Calibration, frame freezing, elixir sampling, and template teaching endpoints."""
import logging
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response

from backend.controller.adb import RealGameController, reset_calibration, save_calibration
from backend.models import CalibrationConfig
from backend.schemas import SampleElixir, TeachReference
from backend.vision.runtime import encode_png
from backend.voice.parser import CARDS

router = APIRouter(tags=["calibration"])
_LOGGER = logging.getLogger(__name__)


def apply_calibration(app, saved: dict) -> dict:
    """Propagate validated calibration settings to app state, vision, and hardware controller."""
    app.state.calibration = saved
    if app.state.vision is not None:
        app.state.vision.config = saved
        app.state.vision.elixir_history.clear()
    if isinstance(app.state.engine.game, RealGameController):
        app.state.engine.game.calibration = saved
    return saved


@router.get("/api/calibration")
def get_calibration(request: Request) -> dict:
    """Return active normalized ROI and HSV calibration."""
    return request.app.state.calibration


@router.post("/api/calibration")
async def update_calibration(config: CalibrationConfig, request: Request) -> dict:
    """Validate and save updated calibration settings in Dry Run or Simulation mode."""
    app = request.app
    if app.state.engine.mode == "Live":
        raise HTTPException(409, "Switch to Dry Run before changing phone calibration.")
    async with app.state.vision_lock:
        try:
            saved = save_calibration(config)
        except ValueError as error:
            _LOGGER.warning("Rejected calibration update: %s", error)
            raise HTTPException(422, "Invalid calibration bounds.") from error
        return apply_calibration(app, saved)


@router.post("/api/calibration/reset")
async def reset_phone_calibration(request: Request) -> dict:
    """Restore default phone calibration settings."""
    app = request.app
    if app.state.engine.mode == "Live":
        raise HTTPException(409, "Switch to Dry Run before changing phone calibration.")
    async with app.state.vision_lock:
        return apply_calibration(app, reset_calibration())


@router.post("/api/controller/calibration-frame")
async def freeze_phone_frame(request: Request) -> dict:
    """Freeze the latest Dry Run phone frame for repeatable calibration and teaching."""
    app = request.app
    engine = app.state.engine
    if app.state.vision is None:
        raise HTTPException(503, "Install the hardware dependencies to calibrate the phone.")
    png = engine.latest_frame_png or encode_png(engine.latest_frame_bgr)
    if engine.mode != "Dry Run" or not engine.game.state().connected or not png:
        raise HTTPException(409, "Connect the phone in Dry Run and wait for its screen.")
    try:
        revision = app.state.phone_setup.freeze(png)
    except ValueError as error:
        _LOGGER.warning("Calibration frame decode failed: %s", error)
        raise HTTPException(422, "Unable to decode calibration frame.") from error
    return {"frame": revision}


@router.get("/api/controller/calibration-frame/{revision}")
async def frozen_phone_frame(revision: int, request: Request) -> Response:
    """Serve the frozen PNG image matching the current frame revision."""
    setup = request.app.state.phone_setup
    if revision != setup.revision or not setup.frozen_png:
        raise HTTPException(404, "Capture a new calibration frame.")
    return Response(content=setup.frozen_png, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/api/controller/teach")
async def teach_phone(body: TeachReference, request: Request) -> dict:
    """Save a static Battle HUD reference box or register a card slot template."""
    app = request.app
    setup = app.state.phone_setup
    engine = app.state.engine
    async with app.state.vision_lock:
        if engine.mode != "Dry Run" or body.frame != setup.revision or setup.frozen is None:
            raise HTTPException(409, "Capture a new calibration frame in Dry Run.")
        try:
            if body.bounds is not None and body.slot is None and body.card is None:
                left, top, right, bottom = body.bounds
                if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
                    raise ValueError("Select a valid battle HUD box.")
                setup.teach_match(body.bounds)
            elif body.slot is not None and body.card in CARDS and body.bounds is None:
                app.state.vision.register_template(setup.frozen, body.slot, body.card, f"phone-{uuid4().hex}.png")
            else:
                raise ValueError("Select a battle HUD box or choose a card and slot.")
        except ValueError as error:
            _LOGGER.warning("Teach validation failed: %s", error)
            raise HTTPException(422, "Unable to save reference or card template.") from error
    return {"saved": True}


@router.post("/api/controller/sample-elixir")
async def sample_elixir_color(body: SampleElixir, request: Request) -> dict:
    """Sample HSV elixir fill thresholds from a point in the frozen calibration frame."""
    app = request.app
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
            _LOGGER.warning("Elixir sample failed: %s", error)
            raise HTTPException(422, "Click inside a bright filled elixir segment.") from error
        return apply_calibration(app, saved)


@router.delete("/api/controller/teach/card/{card_name}")
async def delete_taught_card(card_name: str, request: Request) -> dict:
    """Delete saved PNG templates for a single card when not in Live mode."""
    app = request.app
    if app.state.engine.mode == "Live":
        raise HTTPException(409, "Switch to Dry Run before modifying card templates.")
    if app.state.vision is None:
        raise HTTPException(503, "Vision engine unavailable.")
    async with app.state.vision_lock:
        try:
            removed = app.state.vision.delete_templates(card_name)
        except ValueError as error:
            _LOGGER.warning("Delete taught card failed: %s", error)
            raise HTTPException(404, "Card template not found.") from error
    return {"removed": removed}


@router.delete("/api/controller/teach/battle-reference")
async def delete_battle_reference(request: Request) -> dict:
    """Remove the saved Battle HUD verification sample."""
    app = request.app
    if app.state.engine.mode == "Live":
        raise HTTPException(409, "Switch to Dry Run before modifying the battle HUD reference.")
    async with app.state.vision_lock:
        app.state.phone_setup.clear_reference()
    return {"cleared": True}
