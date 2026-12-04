import asyncio
from collections import deque
from time import monotonic, time
from typing import Literal, Protocol

from backend.models import Command, ExecutionResult, GameState, Position
from backend.voice.parser import CARDS, CONTROL, normalize, parse


class InsufficientElixirError(ValueError):
    """Raised when a command is valid except for insufficient current elixir."""


class GameController(Protocol):
    def state(self) -> GameState: ...
    async def deploy(self, slot: int, position: Position) -> tuple[str, str]: ...


def validate(command: Command, state: GameState) -> int:
    if not state.connected or not state.match_active or time() - state.timestamp > 2:
        raise ValueError("A recent, connected, active game state is required.")
    card = next((item for item in state.hand if item.card == command.card), None)
    if card is None or card.cost is None:
        raise ValueError(f"{command.card} is not currently in your hand.")
    if card.confidence < 0.85 or state.elixir_confidence < 0.8:
        raise ValueError("Card or elixir recognition confidence is too low.")
    if CARDS[command.card]["type"] != "spell" and command.position.y < 0.5:
        raise ValueError("This card must be placed on your side of the arena.")
    if state.elixir < card.cost:
        raise InsufficientElixirError(
            f"{command.card} requires {card.cost} elixir; you have {int(state.elixir)}."
        )
    return card.slot


class Engine:
    """Central event-driven command validator, action queue, and metrics tracker."""

    def __init__(
        self,
        game: GameController,
        wait_for_elixir: bool = True,
        wait_timeout_s: float = 8.0,
        dedup_window_s: float = 1.5,
    ):
        self.game = game
        self.mode: Literal["Simulation", "Dry Run", "Live"] = "Simulation"
        self.wait_for_elixir = wait_for_elixir
        self.wait_timeout_s = wait_timeout_s
        self.dedup_window_s = dedup_window_s

        self.pending: deque[tuple[Command, float]] = deque()
        self.history: deque[dict] = deque(maxlen=30)
        self.events: deque[dict] = deque(maxlen=60)
        self.parse_latencies: deque[float] = deque(maxlen=50)
        self.speech_latencies: deque[float] = deque(maxlen=50)

        self.sequence = 0
        self.worker: asyncio.Task | None = None
        self.current: Command | None = None
        self.wait_deadline: float | None = None
        self.stopped = False
        self.stop_listening = lambda: None
        self.announce = lambda message: None
        self.previous_position: Position | None = None
        self.pointer_position: Position | None = None

        self._last_voice_text = ""
        self._last_voice_at = 0.0

        # Live controller / vision telemetry
        self.latest_frame_png: bytes | None = None
        self.latest_debug_png: bytes | None = None
        self.latest_frame_bgr = None
        self.latest_debug_bgr = None
        self.latest_preview_jpeg: bytes | None = None
        self.latest_debug_jpeg: bytes | None = None
        self.preview_version = 0
        self.debug_version = 0
        self.preview_condition = asyncio.Condition()
        self.capture_source: str | None = None
        self.frame_id = 0
        self.vision_ms: float | None = None
        self.capture_ms: float | None = None
        self.capture_fps: float | None = None
        self.controller_error: str | None = None
        self.mic_level: int = 0

    def emit(self, kind: str, **data) -> None:
        self.sequence += 1
        self.events.append({"sequence": self.sequence, "type": kind, "timestamp": time(), **data})

    def wait_remaining_s(self) -> float | None:
        if self.wait_deadline is None or self.current is None:
            return None
        return round(max(0.0, self.wait_deadline - monotonic()), 1)

    def submit(
        self,
        text: str,
        from_voice: bool = False,
        speech_latency_ms: float = 0.0,
        pointer: Position | None = None,
    ) -> list[Command]:
        normalized = normalize(text)
        control = CONTROL.get(normalized)
        if control:
            if control == "stop":
                self.stop_listening()
            elif control == "emergency":
                self.stop_listening()
                self.emergency()
            else:
                self.clear(one=control == "cancel")
            return []
        if self.stopped:
            raise ValueError("Emergency stop is active. Resume before submitting.")
        now = monotonic()
        if from_voice and normalized == self._last_voice_text and (now - self._last_voice_at) < self.dedup_window_s:
            return []
        if from_voice:
            self._last_voice_text = normalized
            self._last_voice_at = now

        start = monotonic()
        active_pointer = pointer or self.pointer_position
        commands = parse(text, self.previous_position, active_pointer)
        parse_ms = (monotonic() - start) * 1000
        self.parse_latencies.append(parse_ms)
        if len(self.pending) + len(commands) > 32:
            raise ValueError("The queue is full.")
        self.previous_position = commands[-1].position
        self.emit("parsed", latency_ms=parse_ms, count=len(commands))
        self.pending.extend((command, start - speech_latency_ms / 1000) for command in commands)
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(self.run())
        return commands

    def clear(self, one: bool = False) -> None:
        while self.pending:
            command, start = self.pending.popleft()
            self.record(command, start, "cancelled", "Removed from queue.")
            if one:
                break

    def emergency(self) -> None:
        self.stopped = True
        self.wait_deadline = None
        self.clear()
        self.emit("emergency_stop", message="Emergency stop activated.")
        if self.worker and not self.worker.done():
            self.worker.cancel()
            self.worker = None

    def record(
        self,
        command: Command,
        start: float,
        status: str,
        message: str,
        slot: int | None = None,
        execution: float | None = None,
    ) -> None:
        result = ExecutionResult(
            command_id=command.command_id,
            card=command.card,
            status=status,
            message=message,
            slot=slot,
            execution_latency_ms=execution,
            total_latency_ms=(monotonic() - start) * 1000,
        )
        self.history.appendleft({
            **result.model_dump(),
            "position": command.position.model_dump(),
            "completed_at": time(),
        })
        self.emit("result", result=result.model_dump())

    async def run(self) -> None:
        while self.pending and not self.stopped:
            command, start = self.pending.popleft()
            self.current = command
            try:
                slot = None
                deadline = monotonic() + self.wait_timeout_s
                while not self.stopped:
                    try:
                        slot = validate(command, self.game.state())
                        self.wait_deadline = None
                        break
                    except InsufficientElixirError:
                        if not self.wait_for_elixir or monotonic() >= deadline:
                            self.wait_deadline = None
                            raise
                        self.wait_deadline = deadline
                        await asyncio.sleep(0.25)
                if self.stopped or slot is None:
                    self.record(command, start, "cancelled", "Emergency stop.")
                    continue
                execution = monotonic()
                status, message = await self.game.deploy(slot, command.position)
                if status in {"simulated", "success"}:
                    self.announce(f"{command.card} deployed")
                elif status == "input_sent":
                    self.announce(f"{command.card} input sent")
                self.record(
                    command,
                    start,
                    status,
                    message,
                    slot,
                    (monotonic() - execution) * 1000,
                )
                if status == "unconfirmed":
                    self.clear()
            except InsufficientElixirError as error:
                self.record(command, start, "rejected", str(error))
                self.announce("Not enough elixir")
            except ValueError as error:
                self.record(command, start, "rejected", str(error))
            except (OSError, RuntimeError, TimeoutError) as error:
                self.record(command, start, "failed", str(error))
                self.clear()
            except asyncio.CancelledError:
                self.record(command, start, "cancelled", "Emergency stop.")
                raise
            finally:
                self.wait_deadline = None
                self.current = None

    @staticmethod
    def _percentile(values: list[float], pct: int) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        idx = max(0, min(len(ordered) - 1, (pct * len(ordered) + 99) // 100 - 1))
        return ordered[idx]

    def metrics(self) -> dict:
        ok_statuses = {"simulated", "success", "input_sent"}
        total_latencies = [
            item["total_latency_ms"] for item in self.history if item["status"] in ok_statuses
        ]
        exec_latencies = [
            item["execution_latency_ms"]
            for item in self.history
            if item["status"] in ok_statuses and item["execution_latency_ms"] is not None
        ]
        completed = [item for item in self.history if item["status"] != "cancelled"]
        success_rate = (len(total_latencies) / len(completed)) if completed else None
        return {
            "samples": len(total_latencies),
            "success_rate": round(success_rate, 3) if success_rate is not None else None,
            "p50_ms": self._percentile(total_latencies, 50),
            "p95_ms": self._percentile(total_latencies, 95),
            "parse_p50_ms": self._percentile(list(self.parse_latencies), 50),
            "speech_p50_ms": self._percentile(list(self.speech_latencies), 50),
            "controller_p50_ms": self._percentile(exec_latencies, 50),
            "vision_ms": self.vision_ms,
            "capture_ms": self.capture_ms,
            "capture_fps": self.capture_fps,
        }
