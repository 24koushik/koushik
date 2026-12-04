import asyncio
import time
import pytest

from backend.core.engine import Engine, InsufficientElixirError, validate
from backend.mock.game import MockGame
from backend.models import Command, Position


def make_cmd(card: str, zone: str = "middle", x: float = 0.5, y: float = 0.65) -> Command:
    return Command(
        command_id="test-1",
        card=card,
        position=Position(zone=zone, x=x, y=y),
        original_text=f"{card} {zone}",
    )


def test_validation_rules():
    game = MockGame(elixir=8)
    state = game.state()

    # Valid troop on own side
    assert validate(make_cmd("Valkyrie"), state) == 1

    # Spell allowed on enemy side
    assert validate(make_cmd("Fireball", "right tower", 0.77, 0.23), state) == 2

    # Troop rejected on enemy side
    with pytest.raises(ValueError, match="your side"):
        validate(make_cmd("Valkyrie", "right tower", 0.77, 0.23), state)

    # Missing card from hand
    with pytest.raises(ValueError, match="not currently in your hand"):
        validate(make_cmd("Giant"), state)

    # Insufficient elixir raises InsufficientElixirError
    low_state = state.model_copy(update={"elixir": 2.0})
    with pytest.raises(InsufficientElixirError, match="requires 4 elixir"):
        validate(make_cmd("Valkyrie"), low_state)

    # Low confidence rejected
    low_conf = state.model_copy(update={"elixir_confidence": 0.4})
    with pytest.raises(ValueError, match="confidence is too low"):
        validate(make_cmd("Valkyrie"), low_conf)

    # Stale state rejected
    stale = state.model_copy(update={"timestamp": time.time() - 5})
    with pytest.raises(ValueError, match="recent"):
        validate(make_cmd("Valkyrie"), stale)


def test_mock_sequential_execution_and_rotation():
    async def scenario():
        game = MockGame(elixir=9, delay=0.02, regen_seconds=100.0)
        engine = Engine(game, wait_for_elixir=False)
        initial_hand = list(game.hand)

        cmds = engine.submit("Valkyrie middle, then Fireball right bridge")
        assert len(cmds) == 2
        await engine.worker

        assert len(engine.history) == 2
        assert all(row["status"] == "simulated" for row in engine.history)
        assert game.hand[0] != initial_hand[0]
        assert game.hand[1] != initial_hand[1]
        assert engine.metrics()["samples"] == 2
        assert engine.metrics()["p50_ms"] is not None

    asyncio.run(scenario())


def test_waiting_queue_and_emergency_stop():
    async def scenario():
        game = MockGame(elixir=2, delay=0.01, regen_seconds=0.1)
        engine = Engine(game, wait_for_elixir=True, wait_timeout_s=2.0)

        engine.submit("Valkyrie middle")
        await engine.worker
        assert engine.history[0]["status"] == "simulated"

        assert len(engine.submit("Valkyrie middle", from_voice=True)) == 1
        assert engine.submit("Valkyrie middle", from_voice=True) == []

        engine.emergency()
        with pytest.raises(ValueError, match="Emergency stop"):
            engine.submit("Knight left")

    asyncio.run(scenario())
