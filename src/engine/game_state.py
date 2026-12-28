"""Game state containers and strict PublicGameView information boundary."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

from src import config
from src.ai.belief_state import BeliefState
from src.ai.decision_trace import AIDecisionTrace
from src.core.graph import CityGraph
from src.core.models import Difficulty, GameMode, Player, Role, Transport


@dataclass(frozen=True)
class PublicPlayerView:
    """Read-only public projection of a player whose position is visible."""

    id: str
    name: str
    role: Role
    position: int
    tickets: Mapping[Transport, int]
    is_human: bool


@dataclass(frozen=True)
class PublicGameView:
    """Sanitized game state visible to Detectives and public UI panels.

    Information Security Guarantee:
    This object NEVER stores or exposes Mr. X's hidden position between reveal
    rounds. `revealed_mr_x_position` is `None` unless Mr. X has already moved
    on a reveal round in the current round or the game has ended.
    """

    round_num: int
    max_rounds: int
    active_player_id: str
    active_role: Role
    detectives: tuple[PublicPlayerView, ...]
    mr_x_tickets: Mapping[Transport, int]
    mr_x_log: tuple[tuple[int, Transport], ...]
    reveal_history: tuple[tuple[int, int], ...]
    revealed_mr_x_position: int | None
    belief_state: BeliefState | None
    last_ai_trace: AIDecisionTrace | None
    event_log: tuple[str, ...]
    is_game_over: bool
    winner: Role | None
    game_over_reason: str


@dataclass
class GameState:
    """Authoritative internal game state managed by GameController."""

    graph: CityGraph
    mode: GameMode
    difficulty: Difficulty
    mr_x: Player
    detectives: list[Player]
    round_num: int = 1
    max_rounds: int = config.MAX_ROUNDS
    reveal_rounds: tuple[int, ...] = config.REVEAL_ROUNDS
    active_player_idx: int = 0
    moved_this_round: set[str] = field(default_factory=set)   # Detectives who have moved or been skipped.
    mr_x_log: list[tuple[int, Transport]] = field(default_factory=list)
    reveal_history: list[tuple[int, int]] = field(default_factory=list)
    current_round_revealed_pos: int | None = None
    belief_state: BeliefState | None = None
    last_ai_trace: AIDecisionTrace | None = None
    ai_trace_history: list[AIDecisionTrace] = field(default_factory=list)
    event_log: list[str] = field(default_factory=list)
    is_game_over: bool = False
    winner: Role | None = None
    game_over_reason: str = ""

    @property
    def turn_order(self) -> list[Player]:
        """Default turn order: Mr. X -> D1 -> D2 -> D3. Human detectives may swap."""
        return [self.mr_x, *self.detectives]

    @property
    def current_player(self) -> Player:
        """Return the player whose turn it currently is."""
        if not (0 <= self.active_player_idx < len(self.turn_order)):
            return self.mr_x
        return self.turn_order[self.active_player_idx]

    @property
    def detective_positions(self) -> set[int]:
        """Return the set of nodes currently occupied by detectives."""
        return {detective.position for detective in self.detectives}

    def to_public_view(self) -> PublicGameView:
        """Build a read-only PublicGameView with zero hidden Mr. X leakage."""
        public_detectives = tuple(
            PublicPlayerView(
                id=d.id,
                name=d.name,
                role=d.role,
                position=d.position,
                tickets=MappingProxyType(dict(d.tickets)),
                is_human=d.is_human,
            )
            for d in self.detectives
        )
        exposed_mr_x_pos = (
            self.mr_x.position
            if self.is_game_over
            else self.current_round_revealed_pos
        )
        belief_snapshot = (
            self.belief_state.snapshot() if self.belief_state is not None else None
        )
        # Security boundary: never expose Mr. X's internal decision trace to
        # Detectives or Mode A UI while the game is still in progress.
        public_ai_trace = (
            self.last_ai_trace
            if self.last_ai_trace is not None
            and (self.last_ai_trace.actor_id != "mr_x" or self.is_game_over)
            else None
        )
        return PublicGameView(
            round_num=self.round_num,
            max_rounds=self.max_rounds,
            active_player_id=self.current_player.id,
            active_role=self.current_player.role,
            detectives=public_detectives,
            mr_x_tickets=MappingProxyType(dict(self.mr_x.tickets)),
            mr_x_log=tuple(self.mr_x_log),
            reveal_history=tuple(self.reveal_history),
            revealed_mr_x_position=exposed_mr_x_pos,
            belief_state=belief_snapshot,
            last_ai_trace=public_ai_trace,
            event_log=tuple(self.event_log),
            is_game_over=self.is_game_over,
            winner=self.winner,
            game_over_reason=self.game_over_reason,
        )
