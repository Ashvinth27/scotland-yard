"""Turn-based game engine coordinating movement, reveals, skips, and win checks."""

from __future__ import annotations

import random
from dataclasses import dataclass

from src import config
from src.ai.agents import AIAgentManager
from src.ai.belief_state import BeliefState
from src.ai.decision_trace import AIDecisionTrace
from src.ai.pathfinding import Pathfinder
from src.core.graph import CityGraph
from src.core.map_loader import load_default_city_map
from src.core.models import Difficulty, GameMode, Move, Player, Role, Transport
from src.core.rules import RulesEngine
from src.engine.game_state import GameState, PublicGameView


class IllegalMoveError(ValueError):
    """Raised when a player or caller attempts an invalid game move."""


@dataclass(frozen=True)
class MoveOutcome:
    """Summary of what happened immediately after a move was applied."""

    move: Move
    round_num: int
    revealed_position: int | None
    skipped_detectives: tuple[str, ...]
    is_game_over: bool
    winner: Role | None
    reason: str


class GameController:
    """Manages game setup, move validation, turn progression, and win states."""

    def __init__(self, graph: CityGraph | None = None) -> None:
        self.graph: CityGraph = graph if graph is not None else load_default_city_map()
        self.pathfinder = Pathfinder(self.graph)
        self.ai_manager = AIAgentManager(self.graph, self.pathfinder)
        self.state: GameState | None = None
        self._last_start_options: dict[str, object] | None = None

    def start_new_game(
        self,
        mode: GameMode,
        difficulty: Difficulty,
        mr_x_start: int | None = None,
        detective_starts: tuple[int, ...] | list[int] | None = None,
        mr_x_tickets: dict[Transport, int] | None = None,
        detective_tickets: dict[Transport, int] | None = None,
        max_rounds: int = config.MAX_ROUNDS,
        reveal_rounds: tuple[int, ...] = config.REVEAL_ROUNDS,
        rng_seed: int | None = None,
    ) -> GameState:
        """Initialize a fresh match with validated spawns and ticket pools."""
        det_spawns = self._resolve_detective_spawns(detective_starts)
        mr_x_pos = self._resolve_mr_x_spawn(mr_x_start, set(det_spawns), rng_seed)

        base_mr_x_tickets = (
            dict(mr_x_tickets)
            if mr_x_tickets is not None
            else {Transport(k): v for k, v in config.MR_X_INITIAL_TICKETS.items()}
        )
        base_det_tickets = (
            dict(detective_tickets)
            if detective_tickets is not None
            else {Transport(k): v for k, v in config.DETECTIVE_INITIAL_TICKETS.items()}
        )

        mr_x_is_human = mode == GameMode.HUMAN_MR_X
        det_is_human = mode == GameMode.HUMAN_DETECTIVES

        mr_x = Player(
            id="mr_x",
            name="Mr. X",
            role=Role.MR_X,
            position=mr_x_pos,
            tickets=base_mr_x_tickets,
            is_human=mr_x_is_human,
        )

        detectives = [
            Player(
                id=f"detective_{idx + 1}",
                name=config.DETECTIVE_NAMES[idx],
                role=Role.DETECTIVE,
                position=det_spawns[idx],
                tickets=dict(base_det_tickets),
                is_human=det_is_human,
            )
            for idx in range(config.NUM_DETECTIVES)
        ]

        self.state = GameState(
            graph=self.graph,
            mode=mode,
            difficulty=difficulty,
            mr_x=mr_x,
            detectives=detectives,
            round_num=1,
            max_rounds=max_rounds,
            reveal_rounds=reveal_rounds,
            active_player_idx=0,
            belief_state=BeliefState.initialize(
                self.graph, {d.position for d in detectives}
            ),
            event_log=[
                f"Game started ({mode.value}, {difficulty.value}). "
                f"Detectives deployed at {list(det_spawns)}."
            ],
        )

        self._last_start_options = {
            "mode": mode,
            "difficulty": difficulty,
            "max_rounds": max_rounds,
            "reveal_rounds": reveal_rounds,
        }

        # Edge case: verify Mr. X has at least one legal move at Round 1 start.
        if not RulesEngine.get_legal_moves(
            self.graph, self.state.mr_x, self.state.detective_positions
        ):
            self._end_game(
                Role.DETECTIVE,
                "Mr. X has no legal moves at the start of Round 1 — Detectives win.",
            )

        return self.state

    def _resolve_detective_spawns(
        self, detective_starts: tuple[int, ...] | list[int] | None
    ) -> tuple[int, ...]:
        """Validate or pick default starting nodes for the 3 detectives."""
        if detective_starts is not None:
            spawns = tuple(detective_starts)
        elif len(self.graph.detective_spawns) == config.NUM_DETECTIVES:
            spawns = self.graph.detective_spawns
        else:
            sorted_nodes = sorted(self.graph.nodes)
            if len(sorted_nodes) < config.NUM_DETECTIVES + 1:
                raise ValueError("Graph must have at least 4 nodes for 1 Mr. X and 3 Detectives.")
            spawns = tuple(sorted_nodes[: config.NUM_DETECTIVES])

        if len(spawns) != config.NUM_DETECTIVES:
            raise ValueError(f"Expected {config.NUM_DETECTIVES} detective spawns, got {len(spawns)}.")
        if len(set(spawns)) != len(spawns):
            raise ValueError("Detectives cannot spawn on the same node.")
        for node_id in spawns:
            if node_id not in self.graph.nodes:
                raise ValueError(f"Detective spawn node {node_id} does not exist.")
        return spawns

    def _resolve_mr_x_spawn(
        self,
        mr_x_start: int | None,
        detective_spawns: set[int],
        rng_seed: int | None,
    ) -> int:
        """Validate or pick a legal starting node for Mr. X away from detectives."""
        if mr_x_start is not None:
            if mr_x_start not in self.graph.nodes:
                raise ValueError(f"Mr. X spawn node {mr_x_start} does not exist.")
            if mr_x_start in detective_spawns:
                raise ValueError("Mr. X cannot spawn on a detective's starting node.")
            return mr_x_start

        candidates = [n for n in sorted(self.graph.nodes) if n not in detective_spawns]
        if not candidates:
            raise ValueError("No valid starting location available for Mr. X.")

        # Prefer starting at a node not directly adjacent to any detective.
        adjacent_to_detectives: set[int] = set()
        for det_pos in detective_spawns:
            adjacent_to_detectives.update(self.graph.get_neighbor_ids(det_pos))

        safe_candidates = [n for n in candidates if n not in adjacent_to_detectives]
        pool = safe_candidates if safe_candidates else candidates
        rng = random.Random(rng_seed)
        return rng.choice(pool)

    def _require_state(self) -> GameState:
        if self.state is None:
            raise RuntimeError("No active game. Call start_new_game() first.")
        return self.state

    def get_public_view(self) -> PublicGameView:
        """Return the sanitized public view for UI and Detective AI."""
        return self._require_state().to_public_view()

    def get_current_player(self) -> Player:
        """Return the active player for the current turn."""
        return self._require_state().current_player

    def get_legal_moves_for_current_player(self) -> list[Move]:
        """Return all legal moves for whoever's turn it currently is."""
        state = self._require_state()
        if state.is_game_over:
            return []
        return RulesEngine.get_legal_moves(
            state.graph, state.current_player, state.detective_positions
        )

    def restart_game(self, rng_seed: int | None = None) -> GameState:
        """Restart a fresh match using the previous game's mode and difficulty."""
        if self._last_start_options is None:
            raise RuntimeError("No previous game configuration to restart.")
        return self.start_new_game(
            mode=self._last_start_options["mode"],  # type: ignore[arg-type]
            difficulty=self._last_start_options["difficulty"],  # type: ignore[arg-type]
            max_rounds=self._last_start_options["max_rounds"],  # type: ignore[arg-type]
            reveal_rounds=self._last_start_options["reveal_rounds"],  # type: ignore[arg-type]
            rng_seed=rng_seed,
        )

    def get_legal_moves_grouped(self) -> dict[int, list[Transport]]:
        """Return legal moves grouped by destination node for UI/CLI selection."""
        grouped: dict[int, list[Transport]] = {}
        for move in self.get_legal_moves_for_current_player():
            grouped.setdefault(move.destination, []).append(move.transport)
        return grouped

    def get_switchable_detectives(self) -> list[str]:
        """Human detectives who could take this turn instead of the active one."""
        state = self._require_state()
        active = state.current_player
        if state.is_game_over or active.role != Role.DETECTIVE or not active.is_human:
            return []
        return [
            d.id for d in state.detectives
            if d.is_human and d is not active and d.id not in state.moved_this_round
            and RulesEngine.get_legal_moves(state.graph, d, state.detective_positions)
        ]

    def select_detective(self, player_id: str) -> None:
        """Let another human detective move first. Each still moves once a round."""
        state = self._require_state()
        if player_id not in self.get_switchable_detectives():
            raise IllegalMoveError("That detective can't move now.")
        state.active_player_idx = [p.id for p in state.turn_order].index(player_id)

    def get_active_human_position(self) -> int | None:
        """Return the current player's node ONLY if that player is human-controlled."""
        player = self.get_current_player()
        return player.position if player.is_human else None

    def try_apply_move(self, move: Move) -> tuple[bool, MoveOutcome | None, str]:
        """Safely validate and apply a move without raising on invalid input.

        Returns (success, outcome_or_none, error_message). If invalid, the game
        state remains completely unchanged.
        """
        is_valid, error_msg = self.validate_move(move)
        if not is_valid:
            return False, None, error_msg
        outcome = self.apply_move(move)
        return True, outcome, ""

    def choose_ai_move(self) -> AIDecisionTrace:
        """Pick (without applying) the AI move for the current non-human player."""
        state = self._require_state()
        if state.is_game_over:
            raise RuntimeError("Cannot step AI turn after game is over.")
        player = state.current_player
        if player.is_human:
            raise RuntimeError(
                f"Current player '{player.name}' is human-controlled, not AI."
            )
        if player.role == Role.MR_X:
            return self.ai_manager.choose_mr_x_move(state)
        # Detectives only ever receive the sanitized public view.
        return self.ai_manager.choose_detective_move(
            player, state.to_public_view(), state.difficulty
        )

    def step_ai_turn(self) -> tuple[MoveOutcome, AIDecisionTrace]:
        """Compute and apply one AI move for the current non-human player."""
        trace = self.choose_ai_move()
        state = self._require_state()
        state.last_ai_trace = trace
        state.ai_trace_history.append(trace)
        outcome = self.apply_move(trace.chosen_move)
        return outcome, trace

    def run_ai_turns_until_human_or_over(
        self,
    ) -> list[tuple[MoveOutcome, AIDecisionTrace]]:
        """Execute consecutive AI turns until a human turn or game end is reached."""
        results: list[tuple[MoveOutcome, AIDecisionTrace]] = []
        state = self._require_state()
        while not state.is_game_over and not state.current_player.is_human:
            results.append(self.step_ai_turn())
        return results

    def validate_move(self, move: Move) -> tuple[bool, str]:
        """Check whether move is legal in the current state without mutating it."""
        state = self._require_state()
        if state.is_game_over:
            return False, "Game is already over."
        return RulesEngine.validate_move(
            state.graph, state.current_player, move, state.detective_positions
        )

    def apply_move(self, move: Move) -> MoveOutcome:
        """Validate and execute move, then advance turns, skips, reveals, and win checks."""
        state = self._require_state()
        is_valid, error_msg = self.validate_move(move)
        if not is_valid:
            raise IllegalMoveError(error_msg)

        player = state.current_player
        move_round = state.round_num
        player.spend_ticket(move.transport)
        player.position = move.destination

        revealed_pos: int | None = None
        skipped_detectives: list[str] = []

        if player.role == Role.MR_X:
            state.mr_x_log.append((move_round, move.transport))
            if state.belief_state is not None:
                state.belief_state.update_on_mr_x_move(
                    state.graph, move.transport, state.detective_positions
                )
            if RulesEngine.is_reveal_round(move_round, state.reveal_rounds):
                state.current_round_revealed_pos = player.position
                state.reveal_history.append((move_round, player.position))
                revealed_pos = player.position
                if state.belief_state is not None:
                    state.belief_state.update_on_reveal(
                        state.graph, player.position, state.detective_positions
                    )
                state.event_log.append(
                    f"Round {move_round}: Mr. X used {move.transport.value} "
                    f"and REVEALED at node {player.position}!"
                )
            else:
                state.current_round_revealed_pos = None
                state.event_log.append(
                    f"Round {move_round}: Mr. X traveled by {move.transport.value}."
                )

            state.moved_this_round.clear()
            skipped_detectives = self._advance_detectives_or_next_round()
        else:
            state.event_log.append(
                f"Round {move_round}: {player.name} moved to node {move.destination} "
                f"via {move.transport.value}."
            )
            if RulesEngine.check_capture(state.mr_x.position, state.detective_positions):
                if state.belief_state is not None:
                    state.belief_state.update_on_reveal(state.graph, state.mr_x.position)
                self._end_game(
                    Role.DETECTIVE,
                    f"{player.name} captured Mr. X at node {state.mr_x.position} "
                    f"in Round {move_round}!",
                )
            else:
                if state.belief_state is not None:
                    state.belief_state.update_on_detective_move(move.destination)
                state.moved_this_round.add(player.id)
                skipped_detectives = self._advance_detectives_or_next_round()

        return MoveOutcome(
            move=move,
            round_num=move_round,
            revealed_position=revealed_pos,
            skipped_detectives=tuple(skipped_detectives),
            is_game_over=state.is_game_over,
            winner=state.winner,
            reason=state.game_over_reason,
        )

    def _advance_detectives_or_next_round(self) -> list[str]:
        """Skip detectives with no legal moves; end round or game when appropriate."""
        state = self._require_state()
        skipped: list[str] = []

        for idx, detective in enumerate(state.detectives, start=1):
            if detective.id in state.moved_this_round:
                continue
            state.active_player_idx = idx
            legal_moves = RulesEngine.get_legal_moves(
                state.graph, detective, state.detective_positions
            )
            if legal_moves:
                return skipped

            skipped.append(detective.id)
            state.event_log.append(
                f"Round {state.round_num}: {detective.name} has no legal moves — turn skipped."
            )
            state.moved_this_round.add(detective.id)

        state.active_player_idx = len(state.turn_order)
        # All detective turns in this round have finished (played or skipped).
        # Check if ALL detectives are currently unable to move anywhere.
        det_positions = state.detective_positions
        all_detectives_stuck = all(
            len(RulesEngine.get_legal_moves(state.graph, d, det_positions)) == 0
            for d in state.detectives
        )
        if all_detectives_stuck:
            self._end_game(
                Role.MR_X,
                f"All detectives have no legal moves in Round {state.round_num} — Mr. X escapes!",
            )
            return skipped

        # Check 20-round survival win condition for Mr. X.
        if state.round_num >= state.max_rounds:
            self._end_game(
                Role.MR_X,
                f"Mr. X survived all {state.max_rounds} rounds and escaped!",
            )
            return skipped

        # Advance to the next round, starting with Mr. X.
        state.round_num += 1
        state.active_player_idx = 0
        state.moved_this_round.clear()
        state.current_round_revealed_pos = None

        if not RulesEngine.get_legal_moves(state.graph, state.mr_x, state.detective_positions):
            self._end_game(
                Role.DETECTIVE,
                f"Mr. X has no legal moves at the start of Round {state.round_num} — Detectives win!",
            )

        return skipped

    def _end_game(self, winner: Role, reason: str) -> None:
        state = self._require_state()
        if not (0 <= state.active_player_idx < len(state.turn_order)):
            state.active_player_idx = 0
        state.is_game_over = True
        state.winner = winner
        state.game_over_reason = reason
        state.event_log.append(reason)
