"""Offline simulated Clash Royale match state and elixir generator."""
import asyncio
from collections import deque
from time import monotonic, time

from backend.models import EnemyThreat, GameState, HandCard, Position
from backend.voice.parser import CARDS


class MockGame:
    """Simulated Clash Royale match environment for offline development and testing."""

    def __init__(self, deck=None, elixir: float = 8.0, delay: float = 0.07, regen_seconds: float = 2.8):
        deck = list(CARDS)[:8] if deck is None else list(deck)
        if len(deck) != 8 or len(set(deck)) != 8 or any(card not in CARDS for card in deck):
            raise ValueError("Provide eight distinct known cards.")
        self.hand = deck[:4]
        self.reserve = deque(deck[4:])
        self.elixir = float(elixir)
        self.delay = delay
        self.regen_seconds = regen_seconds
        self.last_update = monotonic()
        self.active = True
        self.connected = True
        self.enemy_left_destroyed = False
        self.enemy_right_destroyed = False
        self.enemy_threats: list[EnemyThreat] = []

    def state(self) -> GameState:
        """Advance elixir regeneration and return the current simulated GameState."""
        now = monotonic()
        if self.active and self.connected:
            self.elixir = min(10.0, self.elixir + (now - self.last_update) / self.regen_seconds)
        self.last_update = now
        return GameState(
            timestamp=time(),
            match_active=self.active,
            connected=self.connected,
            simulated=True,
            elixir=round(self.elixir, 2),
            elixir_confidence=1.0,
            screen_width=500,
            screen_height=660,
            enemy_left_destroyed=self.enemy_left_destroyed,
            enemy_right_destroyed=self.enemy_right_destroyed,
            enemy_threats=list(self.enemy_threats),
            hand=[
                HandCard(
                    slot=index,
                    card=card,
                    cost=CARDS[card]["cost"],
                    confidence=1.0,
                )
                for index, card in enumerate(self.hand, 1)
            ],
        )

    async def deploy(self, slot: int, position: Position) -> tuple[str, str]:
        """Simulate placing the card in `slot` at `position` and rotating the deck."""
        await asyncio.sleep(self.delay)
        if not self.connected or not self.active:
            raise ValueError("Simulation unavailable.")
        card = self.hand[slot - 1]
        self.state()
        self.elixir = max(0.0, self.elixir - CARDS[card]["cost"])
        self.hand[slot - 1] = self.reserve.popleft()
        self.reserve.append(card)
        return "simulated", f"{card} deployment simulated at {position.zone}."
