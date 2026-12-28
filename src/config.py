"""Central configuration and game constants for Scotland Yard.

Keeping all tunable settings in one file makes the codebase easier to
read, balance, and test without hunting for magic numbers across modules.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Game Rules & Match Structure
# ---------------------------------------------------------------------------
CITY_NAME = "New Veridian"
MAP_FILE_PATH = "data/city_map.json"

NUM_LOCATIONS = 60
NUM_DETECTIVES = 3
MAX_ROUNDS = 20

# Rounds on which Mr. X's exact node is publicly revealed after Mr. X moves.
REVEAL_ROUNDS: tuple[int, ...] = (3, 7, 11, 15, 19)

# Transport identifiers (kept as strings here; wrapped in Transport Enum in Phase 2).
TRANSPORT_TAXI = "TAXI"
TRANSPORT_BUS = "BUS"
TRANSPORT_METRO = "METRO"
TRANSPORTS: tuple[str, ...] = (TRANSPORT_TAXI, TRANSPORT_BUS, TRANSPORT_METRO)

# Starting ticket pools.
# Rule: Tickets are individual to each player, are consumed permanently
# when used, and are NEVER replenished or transferred between players.
MR_X_INITIAL_TICKETS: dict[str, int] = {
    TRANSPORT_TAXI: 10,
    TRANSPORT_BUS: 7,
    TRANSPORT_METRO: 5,
}

DETECTIVE_INITIAL_TICKETS: dict[str, int] = {
    TRANSPORT_TAXI: 10,
    TRANSPORT_BUS: 8,
    TRANSPORT_METRO: 4,
}

DETECTIVE_NAMES: tuple[str, ...] = (
    "Inspector Crimson",
    "Inspector Cobalt",
    "Inspector Amber",
)

# ---------------------------------------------------------------------------
# AI & Search Configuration
# ---------------------------------------------------------------------------
# Search depths count individual player plies (1 full round = 4 plies: X, D1, D2, D3).
MEDIUM_MR_X_DEPTH = 2
MEDIUM_DETECTIVE_DEPTH = 2

HARD_MR_X_DEPTH = 5
HARD_DETECTIVE_DEPTH = 4

# Penalty per round Mr. X could not possibly play with the tickets he would have
# left (Easy and Medium only; Hard relies on search). Without it he spends all
# his Taxi tickets early and strands himself mid-game.
MR_X_STRANDING_PENALTY: dict[str, float] = {
    "EASY": 8.0,
    "MEDIUM": 40.0,
}

# Hard Detective AI evaluates each of the top-K belief hypotheses independently
# at HARD_DETECTIVE_DEPTH and combines them via belief-weighted expected value.
HARD_DETECTIVE_BELIEF_TOP_K = 3

# Benchmark latency target for responsive UI turns (not a hard guarantee).
AI_RESPONSE_TARGET_MS = 200

# Minimum probability threshold when pruning negligible floating-point noise.
BELIEF_EPSILON = 1e-12

# ---------------------------------------------------------------------------
# Pygame Display & Theme Defaults
# ---------------------------------------------------------------------------
WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 800
FPS = 60
WINDOW_TITLE = f"Scotland Yard: {CITY_NAME} (Human vs AI)"

# Transport visual colors (RGB), matching PALETTE in src/presentation.py
TRANSPORT_COLORS: dict[str, tuple[int, int, int]] = {
    TRANSPORT_TAXI: (244, 197, 66),
    TRANSPORT_BUS: (53, 194, 180),
    TRANSPORT_METRO: (242, 85, 61),
}
