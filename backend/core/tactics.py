"""Real-time tactical counter and territory-aware AI move advisor."""
from backend.core.engine import TERRITORY_SPELLS, is_position_allowed
from backend.models import EnemyThreat, GameState
from backend.voice.parser import CARDS, GRID_COLS, GRID_ROWS

SPLASH_AND_MELEE = {
    "Valkyrie", "Knight", "Mini P.E.K.K.A", "P.E.K.K.A", "Mega Knight", "Dark Prince",
    "Prince", "Bowler", "Lumberjack", "Skeleton Army", "Guards", "Bandit", "Royal Ghost",
    "Elite Barbarians", "Barbarians", "Goblins", "Goblin Gang",
}
DEFENSIVE_BUILDINGS = {
    "Cannon", "Tesla", "Inferno Tower", "Bomb Tower", "Tombstone", "Goblin Cage", "Furnace",
}
AIR_COUNTERS = {"Minions", "Bats", "Baby Dragon", "Flying Machine", "Electro Dragon"}
RANGED_BACKLINE = {
    "Musketeer", "Archers", "Dart Goblin", "Wizard", "Electro Wizard", "Ice Wizard",
    "Firecracker", "Hunter", "Magic Archer", "Witch", "Executioner", "Princess",
}
RANGED_OR_AIR = AIR_COUNTERS | RANGED_BACKLINE
HEAVY_SPELLS = {"Fireball", "Poison", "Rocket", "Lightning", "Arrows", "Zap", "Giant Snowball", "Tornado"}
POCKET_AGGRO = {"Knight", "Valkyrie", "Mini P.E.K.K.A", "Hog Rider", "Giant", "Ram Rider", "Elite Barbarians", "Bandit", "Royal Ghost"}


def xy_to_grid(x: float, y: float) -> str:
    col = min(GRID_COLS, max(1, int(x * GRID_COLS) + 1))
    row = min(len(GRID_ROWS) - 1, max(0, int(y * len(GRID_ROWS))))
    return f"{GRID_ROWS[row]}{col}"


def _clamp(v: float, lo: float, hi: float) -> float:
    return round(max(lo, min(hi, v)), 4)


def _pick_card(affordable: list[str], priority_set: set[str]) -> str | None:
    return next((c for c in affordable if c in priority_set), None)


def _defensive_candidates(
    t: EnemyThreat,
    same_lane_count: int,
    affordable: list[str],
) -> list[tuple[str, float, float, str]]:
    """Build prioritized counter-play candidates when enemies threaten our half."""
    candidates: list[tuple[str, float, float, str]] = []
    if (b := _pick_card(affordable, DEFENSIVE_BUILDINGS)):
        kx = 0.50 + (-0.06 if t.lane == "right" else 0.06 if t.lane == "left" else 0.0)
        candidates.append((b, _clamp(kx, 0.36, 0.64), 0.70, f"3-4 pull {t.zone} to center"))
    if same_lane_count >= 2 and (s := _pick_card(affordable, {"Arrows", "Fireball", "Poison", "Zap", "The Log", "Barbarian Barrel"})):
        sy = _clamp(t.y, 0.52 if s in TERRITORY_SPELLS else 0.10, 0.94)
        candidates.append((s, _clamp(t.x, 0.10, 0.90), sy, f"Spell AoE vs stacked {t.zone}"))
    if (m := _pick_card(affordable, SPLASH_AND_MELEE)):
        candidates.append((m, _clamp(t.x, 0.14, 0.86), _clamp(t.y + 0.04, 0.53, 0.88), f"Intercept enemy front at {t.zone}"))
    if (a := _pick_card(affordable, AIR_COUNTERS)):
        ax = t.x + (-0.04 if t.x > 0.5 else 0.04)
        candidates.append((a, _clamp(ax, 0.14, 0.86), _clamp(t.y + 0.03, 0.53, 0.88), f"Air counter flank on {t.zone}"))
    if (r := _pick_card(affordable, RANGED_BACKLINE)):
        rx = t.x + (0.06 if t.x < 0.5 else -0.06)
        candidates.append((r, _clamp(rx, 0.15, 0.85), _clamp(t.y + 0.17, 0.65, 0.90), f"Ranged backline defense vs {t.zone}"))
    if (s := _pick_card(affordable, HEAVY_SPELLS | TERRITORY_SPELLS)):
        sy = _clamp(t.y, 0.52 if s in TERRITORY_SPELLS else 0.05, 0.95)
        candidates.append((s, _clamp(t.x, 0.08, 0.92), sy, f"Spell counter on {t.zone}"))
    return candidates


def _bridge_and_pressure_candidates(
    t: EnemyThreat,
    state: GameState,
    affordable: list[str],
) -> list[tuple[str, float, float, str]]:
    """Build counter-play candidates when enemies are still staging in their half."""
    candidates: list[tuple[str, float, float, str]] = []
    if t.y <= 0.28 and (s := _pick_card(affordable, HEAVY_SPELLS)):
        candidates.append((s, _clamp(t.x, 0.08, 0.92), _clamp(t.y, 0.06, 0.45), f"Spell value on {t.zone} + tower"))
    if state.enemy_left_destroyed and t.lane == "right" and (p := _pick_card(affordable, POCKET_AGGRO)):
        candidates.append((p, 0.22, 0.38, "Exploit open Left Pocket counter-push"))
    elif state.enemy_right_destroyed and t.lane == "left" and (p := _pick_card(affordable, POCKET_AGGRO)):
        candidates.append((p, 0.78, 0.38, "Exploit open Right Pocket counter-push"))
    if (m := _pick_card(affordable, SPLASH_AND_MELEE)):
        candidates.append((m, _clamp(t.x, 0.16, 0.84), 0.56, f"Hold bridge vs {t.zone}"))
    if (a := _pick_card(affordable, AIR_COUNTERS)):
        candidates.append((a, _clamp(t.x, 0.16, 0.84), 0.58, f"Stage air defense vs {t.zone}"))
    if (r := _pick_card(affordable, RANGED_BACKLINE)):
        candidates.append((r, _clamp(t.x, 0.18, 0.82), 0.78, f"Stage defense behind tower vs {t.zone}"))
    if (b := _pick_card(affordable, DEFENSIVE_BUILDINGS)):
        kx = 0.50 + (-0.06 if t.lane == "right" else 0.06 if t.lane == "left" else 0.0)
        candidates.append((b, _clamp(kx, 0.36, 0.64), 0.70, f"Pre-place 3-4 building vs {t.zone}"))
    return candidates


def recommend_counter_move(state: GameState) -> dict | None:
    """Select the highest-value legal counter play from current hand, elixir, and enemy positions."""
    if not state.connected or not state.match_active:
        return None
    affordable = [
        h.card for h in state.hand
        if h.card and h.cost is not None and h.confidence >= 0.78 and h.cost <= state.elixir and h.card in CARDS
    ]
    if not affordable:
        return None

    threats: list[EnemyThreat] = list(state.enemy_threats or [])
    if threats:
        t = threats[0]
        same_lane_count = sum(1 for item in threats if item.lane == t.lane and abs(item.y - t.y) <= 0.14)
        candidates = (
            _defensive_candidates(t, same_lane_count, affordable)
            if t.y >= 0.50
            else _bridge_and_pressure_candidates(t, state, affordable)
        )
        for card, x, y, reason in candidates:
            ok, _ = is_position_allowed(card, x, y, state)
            if ok:
                return {
                    "card": card,
                    "zone": xy_to_grid(x, y),
                    "x": x,
                    "y": y,
                    "reason": reason,
                    "threat_zone": t.zone,
                }

    # Proactive move if at high elixir (9+) and no enemies visible
    if state.elixir >= 9.0:
        if "Miner" in affordable:
            return {"card": "Miner", "zone": "B2", "x": 0.20, "y": 0.21, "reason": "9+ elixir Miner chip", "threat_zone": None}
        if state.enemy_left_destroyed and (p := _pick_card(affordable, POCKET_AGGRO)):
            return {"card": p, "zone": "D2", "x": 0.22, "y": 0.38, "reason": "9+ elixir Left Pocket push", "threat_zone": None}
        if state.enemy_right_destroyed and (p := _pick_card(affordable, POCKET_AGGRO)):
            return {"card": p, "zone": "D5", "x": 0.78, "y": 0.38, "reason": "9+ elixir Right Pocket push", "threat_zone": None}
        troop = next((c for c in affordable if CARDS[c]["type"] == "troop"), affordable[0])
        return {"card": troop, "zone": "H3", "x": 0.42, "y": 0.92, "reason": "Cycle troop at back (9+ elixir)", "threat_zone": None}
    return None
