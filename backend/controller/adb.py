import asyncio
import json
import os
import shutil
from pathlib import Path
from time import time

from backend.models import CalibrationConfig, GameState, HandCard, Position

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
CALIBRATION_PATH = DATA_DIR / "calibration.json"


def load_calibration() -> dict:
    if CALIBRATION_PATH.is_file():
        return json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
    return CalibrationConfig(
        arena=[0.06, 0.12, 0.94, 0.78],
        slots=[
            [0.21, 0.83, 0.36, 0.95],
            [0.39, 0.83, 0.54, 0.95],
            [0.57, 0.83, 0.72, 0.95],
            [0.75, 0.83, 0.90, 0.95],
        ],
        elixir=[0.22, 0.96, 0.94, 0.99],
    ).model_dump()


def save_calibration(config: CalibrationConfig) -> dict:
    data = config.model_dump()
    CALIBRATION_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


class AdbController:
    """Async ADB wrapper for device discovery, screen capture, and input injection."""

    def __init__(self, serial: str | None = None, executable: str | None = None):
        self.serial = serial
        self.executable = executable or shutil.which("adb")

    def is_installed(self) -> bool:
        return bool(self.executable)

    async def run(self, *args: str, selected: bool = True) -> bytes:
        if not self.executable:
            raise RuntimeError("ADB is missing. Add Android platform-tools to PATH.")
        if selected and not self.serial:
            raise RuntimeError("Select an ADB device first.")
        prefix = ["-s", self.serial] if selected else []
        process = await asyncio.create_subprocess_exec(
            self.executable,
            *prefix,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=5)
        except (TimeoutError, asyncio.CancelledError):
            if process.returncode is None:
                process.kill()
            await process.wait()
            raise
        if process.returncode:
            raise RuntimeError(stderr.decode(errors="replace").strip() or "ADB command failed.")
        return stdout

    async def devices(self) -> list[dict[str, str]]:
        output = await self.run("devices", selected=False)
        return [
            dict(zip(("serial", "status"), row.split()[:2]))
            for row in output.decode(errors="replace").splitlines()[1:]
            if len(row.split()) >= 2
        ]

    async def connect(self, address: str) -> str:
        return (await self.run("connect", address, selected=False)).decode(errors="replace").strip()

    async def screen_size(self) -> tuple[int, int]:
        output = (await self.run("shell", "wm", "size")).decode(errors="replace")
        for line in output.splitlines():
            if ":" in line and "x" in line:
                dims = line.split(":")[-1].strip().split("x")
                if len(dims) == 2 and dims[0].isdigit() and dims[1].isdigit():
                    return int(dims[0]), int(dims[1])
        raise RuntimeError(f"Could not parse screen size from: {output}")

    async def capture(self) -> bytes:
        output = await self.run("exec-out", "screencap", "-p")
        if not output.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("ADB did not return a PNG.")
        return output

    async def tap(self, x: int, y: int) -> None:
        await self.run("shell", "input", "tap", str(x), str(y))

    async def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 150) -> None:
        await self.run(
            "shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration_ms)
        )


def map_position(position: Position, arena: list[float], width: int, height: int) -> tuple[int, int]:
    """Convert normalized [0..1] arena coordinates into screen pixel coordinates."""
    left, top, right, bottom = arena
    return (
        round((left + position.x * (right - left)) * (width - 1)),
        round((top + position.y * (bottom - top)) * (height - 1)),
    )


def slot_center(slot: int, slots: list[list[float]], width: int, height: int) -> tuple[int, int]:
    """Return the pixel center (x, y) of hand slot 1..4."""
    left, top, right, bottom = slots[slot - 1]
    return round(((left + right) / 2) * (width - 1)), round(((top + bottom) / 2) * (height - 1))


class RealGameController:
    """Connects AdbController and VisionEngine to execute Dry Run or Live deployments."""

    def __init__(self, adb: AdbController, calibration: dict, live: bool = False):
        self.adb = adb
        self.calibration = calibration
        self.live = live
        self.connected = True
        self.latest_state = GameState(
            timestamp=time(),
            match_active=False,
            connected=False,
            simulated=False,
            elixir=0.0,
            elixir_confidence=0.0,
            hand=[HandCard(slot=i, card=None, cost=None, confidence=0.0) for i in range(1, 5)],
            screen_width=1080,
            screen_height=1920,
        )

    def state(self) -> GameState:
        return self.latest_state

    async def deploy(self, slot: int, position: Position) -> tuple[str, str]:
        st = self.latest_state
        sx, sy = slot_center(slot, self.calibration["slots"], st.screen_width, st.screen_height)
        ax, ay = map_position(position, self.calibration["arena"], st.screen_width, st.screen_height)
        if not self.live:
            return "input_sent", f"Dry Run: would tap slot {slot} ({sx},{sy}) then ({ax},{ay})."
        if os.getenv("ALLOW_LIVE_INPUT", "0") != "1":
            raise ValueError("Live input blocked: set ALLOW_LIVE_INPUT=1 in environment to enable.")

        prev_elixir = st.elixir
        prev_card = st.hand[slot - 1].card
        await self.adb.tap(sx, sy)
        await asyncio.sleep(0.06)
        await self.adb.tap(ax, ay)
        await asyncio.sleep(0.25)

        after = self.latest_state
        if after.hand[slot - 1].card != prev_card or after.elixir < prev_elixir - 0.5:
            return "success", f"Deployed slot {slot} at ({ax},{ay})."
        return "unconfirmed", f"Input sent to ({ax},{ay}); awaiting CV confirmation."
