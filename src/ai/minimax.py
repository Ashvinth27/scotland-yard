"""Minimax and Alpha-Beta Pruning search over simulated Scotland Yard states.

Design & Partial-Observability Note:
- `SearchState` represents a single perfect-information simulation state where
  Mr. X is the MAX player (maximizing Mr. X's utility) and the 3 Detectives act
  sequentially as MIN players (`D1 -> D2 -> D3`, minimizing Mr. X's utility).
- When Mr. X runs search, Mr. X has full knowledge of all positions.
- When Detectives run search at Phase 6, they must supply a *hypothesized*
  Mr. X location via `SearchState.from_public_view(public_view, hypothesized_pos)`.
  At this stage, search solves a single hypothesized world; multi-hypothesis
  probabilistic BeliefState tracking and combination are added in Phases 7-8.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from src.ai.decision_trace import AIDecisionTrace, CandidateEvaluation
from src.ai.heuristics import (
    CAPTURE_SCORE,
    evaluate_detectives_state,
    evaluate_mr_x_state,
)
from src.ai.pathfinding import Pathfinder
from src.core.graph import CityGraph
from src.core.models import Move, Role, Transport
from src.engine.game_state import PublicGameView

_TRANSPORT_ORDER: tuple[Transport, ...] = (
    Transport.TAXI,
    Transport.BUS,
    Transport.METRO,
)
_TRANSPORT_INDEX: dict[Transport, int] = {
    t: idx for idx, t in enumerate(_TRANSPORT_ORDER)
}


@dataclass(frozen=True)
class SearchState:
    """Compact, immutable simulation state used by Minimax and Alpha-Beta."""

    mr_x_pos: int
    detective_positions: tuple[int, ...]
    mr_x_tickets: tuple[int, int, int]
    detective_tickets: tuple[tuple[int, int, int], ...]
    turn_idx: int
    round_num: int
    max_rounds: int
    terminal_winner: Role | None = None

    @classmethod
    def from_public_view(
        cls,
        graph: CityGraph,
        public_view: PublicGameView,
        hypothesized_mr_x_pos: int,
        turn_idx: int | None = None,
    ) -> SearchState:
        """Construct a Detective search state strictly from PublicGameView.

        Never reads hidden GameState internals; requires an explicit hypothesis
        for Mr. X's location (e.g., revealed location or belief candidate).
        """
        if hypothesized_mr_x_pos not in graph.nodes:
            raise ValueError(f"Invalid hypothesized node {hypothesized_mr_x_pos}.")

        det_positions = tuple(d.position for d in public_view.detectives)
        det_tickets = tuple(
            cls._tickets_to_tuple(d.tickets) for d in public_view.detectives
        )
        mr_x_tickets = cls._tickets_to_tuple(public_view.mr_x_tickets)

        if turn_idx is None:
            if public_view.active_player_id == "mr_x":
                resolved_turn_idx = 0
            else:
                resolved_turn_idx = next(
                    (
                        idx + 1
                        for idx, det in enumerate(public_view.detectives)
                        if det.id == public_view.active_player_id
                    ),
                    1,
                )
        else:
            resolved_turn_idx = turn_idx

        winner = public_view.winner
        if winner is None and hypothesized_mr_x_pos in det_positions:
            winner = Role.DETECTIVE

        return cls(
            mr_x_pos=hypothesized_mr_x_pos,
            detective_positions=det_positions,
            mr_x_tickets=mr_x_tickets,
            detective_tickets=det_tickets,
            turn_idx=resolved_turn_idx,
            round_num=public_view.round_num,
            max_rounds=public_view.max_rounds,
            terminal_winner=winner,
        )

    @staticmethod
    def _tickets_to_tuple(tickets: object) -> tuple[int, int, int]:
        from collections.abc import Mapping

        assert isinstance(tickets, Mapping)
        return (
            int(tickets.get(Transport.TAXI, 0)),
            int(tickets.get(Transport.BUS, 0)),
            int(tickets.get(Transport.METRO, 0)),
        )

    def mr_x_ticket_dict(self) -> dict[Transport, int]:
        """Convert Mr. X's compact ticket tuple back to a Transport mapping."""
        return {
            Transport.TAXI: self.mr_x_tickets[0],
            Transport.BUS: self.mr_x_tickets[1],
            Transport.METRO: self.mr_x_tickets[2],
        }


@dataclass(frozen=True)
class SearchResult:
    """Output and performance metrics from a Minimax or Alpha-Beta search."""

    best_move: Move | None
    score: float
    nodes_explored: int
    pruned_count: int
    depth: int
    candidates: tuple[CandidateEvaluation, ...]
    elapsed_ms: float

    def to_decision_trace(
        self,
        actor_id: str,
        actor_name: str,
        algorithm_used: str,
        reason_summary: str,
    ) -> AIDecisionTrace:
        """Convert search output into an AIDecisionTrace for UI/logging."""
        if self.best_move is None:
            raise ValueError("Cannot build AIDecisionTrace without a selected move.")
        return AIDecisionTrace(
            actor_id=actor_id,
            actor_name=actor_name,
            algorithm_used=algorithm_used,
            search_depth=self.depth,
            nodes_explored=self.nodes_explored,
            pruned_count=self.pruned_count,
            candidates=self.candidates[:5],
            chosen_move=self.best_move,
            reason_summary=reason_summary,
            elapsed_ms=self.elapsed_ms,
        )


def get_search_legal_moves(graph: CityGraph, state: SearchState) -> list[Move]:
    """Generate all legal moves for the active player in SearchState.

    Enforces graph connectivity, remaining individual tickets, detective-detective
    non-overlap, and Mr. X avoidance of detective-occupied nodes.
    """
    if state.terminal_winner is not None:
        return []

    det_set = set(state.detective_positions)
    if state.turn_idx == 0:
        pos = state.mr_x_pos
        tickets = state.mr_x_tickets
        player_id = "mr_x"
    else:
        det_idx = state.turn_idx - 1
        pos = state.detective_positions[det_idx]
        tickets = state.detective_tickets[det_idx]
        player_id = f"detective_{state.turn_idx}"

    moves: list[Move] = []
    for edge in graph.get_neighbors(pos):
        t_idx = _TRANSPORT_INDEX[edge.transport]
        if tickets[t_idx] <= 0:
            continue
        if edge.target in det_set:
            continue
        moves.append(Move(player_id=player_id, destination=edge.target, transport=edge.transport))

    moves.sort(key=lambda m: (m.destination, m.transport.value))
    return moves


def _player_has_any_legal_move(
    graph: CityGraph,
    pos: int,
    tickets: tuple[int, int, int],
    det_set: set[int],
) -> bool:
    for edge in graph.get_neighbors(pos):
        if tickets[_TRANSPORT_INDEX[edge.transport]] > 0 and edge.target not in det_set:
            return True
    return False


def _consume_ticket(
    tickets: tuple[int, int, int], transport: Transport
) -> tuple[int, int, int]:
    t_idx = _TRANSPORT_INDEX[transport]
    updated = list(tickets)
    if updated[t_idx] <= 0:
        raise ValueError(f"Simulated move used exhausted {transport.value} ticket.")
    updated[t_idx] -= 1
    return (updated[0], updated[1], updated[2])


def apply_search_move(graph: CityGraph, state: SearchState, move: Move) -> SearchState:
    """Apply a legal Move to SearchState, advancing turns, skips, captures, and rounds."""
    if state.turn_idx == 0:
        next_mr_x_pos = move.destination
        next_mr_x_tickets = _consume_ticket(state.mr_x_tickets, move.transport)
        next_det_positions = state.detective_positions
        next_det_tickets = state.detective_tickets
    else:
        det_idx = state.turn_idx - 1
        next_mr_x_pos = state.mr_x_pos
        next_mr_x_tickets = state.mr_x_tickets

        pos_list = list(state.detective_positions)
        pos_list[det_idx] = move.destination
        next_det_positions = tuple(pos_list)

        t_list = list(state.detective_tickets)
        t_list[det_idx] = _consume_ticket(t_list[det_idx], move.transport)
        next_det_tickets = tuple(t_list)

        # Immediate capture check
        if move.destination == next_mr_x_pos:
            return SearchState(
                mr_x_pos=next_mr_x_pos,
                detective_positions=next_det_positions,
                mr_x_tickets=next_mr_x_tickets,
                detective_tickets=next_det_tickets,
                turn_idx=state.turn_idx,
                round_num=state.round_num,
                max_rounds=state.max_rounds,
                terminal_winner=Role.DETECTIVE,
            )

    det_set = set(next_det_positions)
    num_detectives = len(next_det_positions)
    next_turn_idx = state.turn_idx + 1

    # Skip detectives that have zero legal moves.
    while 1 <= next_turn_idx <= num_detectives:
        d_idx = next_turn_idx - 1
        if _player_has_any_legal_move(
            graph,
            next_det_positions[d_idx],
            next_det_tickets[d_idx],
            det_set,
        ):
            return SearchState(
                mr_x_pos=next_mr_x_pos,
                detective_positions=next_det_positions,
                mr_x_tickets=next_mr_x_tickets,
                detective_tickets=next_det_tickets,
                turn_idx=next_turn_idx,
                round_num=state.round_num,
                max_rounds=state.max_rounds,
                terminal_winner=None,
            )
        next_turn_idx += 1

    # End of round reached (all detective turns finished or skipped).
    all_detectives_stuck = all(
        not _player_has_any_legal_move(
            graph, next_det_positions[i], next_det_tickets[i], det_set
        )
        for i in range(num_detectives)
    )
    if all_detectives_stuck or state.round_num >= state.max_rounds:
        return SearchState(
            mr_x_pos=next_mr_x_pos,
            detective_positions=next_det_positions,
            mr_x_tickets=next_mr_x_tickets,
            detective_tickets=next_det_tickets,
            turn_idx=0,
            round_num=state.round_num,
            max_rounds=state.max_rounds,
            terminal_winner=Role.MR_X,
        )

    # Start next round with Mr. X.
    next_round = state.round_num + 1
    mr_x_can_move = _player_has_any_legal_move(
        graph, next_mr_x_pos, next_mr_x_tickets, det_set
    )
    winner = None if mr_x_can_move else Role.DETECTIVE

    return SearchState(
        mr_x_pos=next_mr_x_pos,
        detective_positions=next_det_positions,
        mr_x_tickets=next_mr_x_tickets,
        detective_tickets=next_det_tickets,
        turn_idx=0,
        round_num=next_round,
        max_rounds=state.max_rounds,
        terminal_winner=winner,
    )


def evaluate_search_state(
    graph: CityGraph,
    pathfinder: Pathfinder,
    state: SearchState,
    remaining_depth: int = 0,
) -> float:
    """Zero-sum state evaluation from Mr. X's (MAX) perspective.

    Shared identically by both Minimax and Alpha-Beta Pruning:
    - Higher scores favor Mr. X (MAX).
    - Lower scores favor Detectives (MIN).
    - Depth tie-breaking (`remaining_depth`) encourages Detectives to capture
      sooner and Mr. X to delay capture as long as possible.
    """
    if state.terminal_winner == Role.DETECTIVE or state.mr_x_pos in state.detective_positions:
        return -(CAPTURE_SCORE + remaining_depth)

    if state.terminal_winner == Role.MR_X:
        return CAPTURE_SCORE + remaining_depth

    mr_x_score = evaluate_mr_x_state(
        graph=graph,
        pathfinder=pathfinder,
        mr_x_pos=state.mr_x_pos,
        detective_positions=state.detective_positions,
        mr_x_tickets=state.mr_x_ticket_dict(),
    )
    det_score = evaluate_detectives_state(
        graph=graph,
        pathfinder=pathfinder,
        detective_positions=state.detective_positions,
        hypotheses={state.mr_x_pos: 1.0},
    )

    combined = mr_x_score - 0.35 * det_score
    return max(-8500.0, min(8500.0, combined))


class MinimaxSolver:
    """Runs unpruned Minimax or Alpha-Beta Pruning over SearchState."""

    def __init__(self, graph: CityGraph, pathfinder: Pathfinder) -> None:
        self.graph = graph
        self.pathfinder = pathfinder
        self._nodes_explored = 0
        self._pruned_count = 0

    def minimax(self, state: SearchState, depth: int) -> SearchResult:
        """Run exact unpruned Minimax search to `depth` plies."""
        if depth < 1:
            raise ValueError("Search depth must be at least 1.")

        start = time.perf_counter()
        self._nodes_explored = 0
        self._pruned_count = 0

        legal_moves = get_search_legal_moves(self.graph, state)
        if not legal_moves:
            score = evaluate_search_state(self.graph, self.pathfinder, state, depth)
            return SearchResult(
                best_move=None,
                score=score,
                nodes_explored=1,
                pruned_count=0,
                depth=depth,
                candidates=(),
                elapsed_ms=round((time.perf_counter() - start) * 1000.0, 3),
            )

        maximizing = state.turn_idx == 0
        best_move = legal_moves[0]
        best_score = -math.inf if maximizing else math.inf
        root_candidates: list[CandidateEvaluation] = []

        self._nodes_explored += 1  # Root node
        for move in legal_moves:
            child_state = apply_search_move(self.graph, state, move)
            child_score = self._minimax_value(child_state, depth - 1)
            root_candidates.append(
                CandidateEvaluation(
                    move=move,
                    score=round(child_score, 3),
                    notes=f"{self.graph.get_node(move.destination).name} ({move.transport.value})",
                )
            )
            if maximizing:
                if child_score > best_score:
                    best_score = child_score
                    best_move = move
            else:
                if child_score < best_score:
                    best_score = child_score
                    best_move = move

        root_candidates.sort(
            key=lambda c: (-c.score if maximizing else c.score, c.move.destination, c.move.transport.value)
        )
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            best_move=best_move,
            score=best_score,
            nodes_explored=self._nodes_explored,
            pruned_count=0,
            depth=depth,
            candidates=tuple(root_candidates),
            elapsed_ms=round(elapsed_ms, 3),
        )

    def _minimax_value(self, state: SearchState, depth: int) -> float:
        self._nodes_explored += 1
        if depth == 0 or state.terminal_winner is not None:
            return evaluate_search_state(self.graph, self.pathfinder, state, depth)

        legal_moves = get_search_legal_moves(self.graph, state)
        if not legal_moves:
            return evaluate_search_state(self.graph, self.pathfinder, state, depth)

        maximizing = state.turn_idx == 0
        if maximizing:
            best = -math.inf
            for move in legal_moves:
                child = apply_search_move(self.graph, state, move)
                val = self._minimax_value(child, depth - 1)
                if val > best:
                    best = val
            return best

        best = math.inf
        for move in legal_moves:
            child = apply_search_move(self.graph, state, move)
            val = self._minimax_value(child, depth - 1)
            if val < best:
                best = val
        return best

    def alphabeta(
        self,
        state: SearchState,
        depth: int,
        use_move_ordering: bool = True,
    ) -> SearchResult:
        """Run exact Alpha-Beta Pruning search, returning the identical optimal score."""
        if depth < 1:
            raise ValueError("Search depth must be at least 1.")

        start = time.perf_counter()
        self._nodes_explored = 0
        self._pruned_count = 0

        legal_moves = get_search_legal_moves(self.graph, state)
        if not legal_moves:
            score = evaluate_search_state(self.graph, self.pathfinder, state, depth)
            return SearchResult(
                best_move=None,
                score=score,
                nodes_explored=1,
                pruned_count=0,
                depth=depth,
                candidates=(),
                elapsed_ms=round((time.perf_counter() - start) * 1000.0, 3),
            )

        maximizing = state.turn_idx == 0
        if use_move_ordering and depth > 1:
            legal_moves = self._order_moves(state, legal_moves, maximizing)

        alpha = -math.inf
        beta = math.inf
        best_move = legal_moves[0]
        best_score = -math.inf if maximizing else math.inf
        root_candidates: list[CandidateEvaluation] = []

        self._nodes_explored += 1  # Root node
        for move in legal_moves:
            child_state = apply_search_move(self.graph, state, move)
            child_score = self._alphabeta_value(
                child_state, depth - 1, alpha, beta, use_move_ordering
            )
            root_candidates.append(
                CandidateEvaluation(
                    move=move,
                    score=round(child_score, 3),
                    notes=f"{self.graph.get_node(move.destination).name} ({move.transport.value})",
                )
            )
            if maximizing:
                if child_score > best_score:
                    best_score = child_score
                    best_move = move
                if best_score > alpha:
                    alpha = best_score
            else:
                if child_score < best_score:
                    best_score = child_score
                    best_move = move
                if best_score < beta:
                    beta = best_score

        root_candidates.sort(
            key=lambda c: (-c.score if maximizing else c.score, c.move.destination, c.move.transport.value)
        )
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            best_move=best_move,
            score=best_score,
            nodes_explored=self._nodes_explored,
            pruned_count=self._pruned_count,
            depth=depth,
            candidates=tuple(root_candidates),
            elapsed_ms=round(elapsed_ms, 3),
        )

    def _alphabeta_value(
        self,
        state: SearchState,
        depth: int,
        alpha: float,
        beta: float,
        use_move_ordering: bool,
    ) -> float:
        self._nodes_explored += 1
        if depth == 0 or state.terminal_winner is not None:
            return evaluate_search_state(self.graph, self.pathfinder, state, depth)

        legal_moves = get_search_legal_moves(self.graph, state)
        if not legal_moves:
            return evaluate_search_state(self.graph, self.pathfinder, state, depth)

        maximizing = state.turn_idx == 0
        if use_move_ordering and depth > 1 and len(legal_moves) > 1:
            legal_moves = self._order_moves(state, legal_moves, maximizing)

        if maximizing:
            value = -math.inf
            for idx, move in enumerate(legal_moves):
                child = apply_search_move(self.graph, state, move)
                val = self._alphabeta_value(
                    child, depth - 1, alpha, beta, use_move_ordering
                )
                if val > value:
                    value = val
                if value > alpha:
                    alpha = value
                if alpha >= beta:
                    self._pruned_count += len(legal_moves) - idx - 1
                    break
            return value

        value = math.inf
        for idx, move in enumerate(legal_moves):
            child = apply_search_move(self.graph, state, move)
            val = self._alphabeta_value(
                child, depth - 1, alpha, beta, use_move_ordering
            )
            if val < value:
                value = val
            if value < beta:
                beta = value
            if alpha >= beta:
                self._pruned_count += len(legal_moves) - idx - 1
                break
        return value

    def _order_moves(
        self, state: SearchState, moves: list[Move], maximizing: bool
    ) -> list[Move]:
        """Lossless move ordering using fast 1-ply evaluation to improve Alpha-Beta cutoffs."""
        scored: list[tuple[float, Move]] = []
        for move in moves:
            child = apply_search_move(self.graph, state, move)
            quick_score = evaluate_search_state(self.graph, self.pathfinder, child, 0)
            scored.append((quick_score, move))

        scored.sort(
            key=lambda item: (
                -item[0] if maximizing else item[0],
                item[1].destination,
                item[1].transport.value,
            )
        )
        return [item[1] for item in scored]

    def evaluate_all_root_moves_alphabeta(
        self,
        state: SearchState,
        depth: int,
        use_move_ordering: bool = True,
    ) -> tuple[dict[Move, float], int, int, float]:
        """Compute exact Alpha-Beta Minimax scores for every legal root move.

        Evaluating each root move with an open (-inf, +inf) window at depth - 1
        guarantees exact Minimax values (never fail-high/fail-low bounds) so
        multiple belief hypotheses can be combined via expected value accurately.
        """
        if depth < 1:
            raise ValueError("Search depth must be at least 1.")

        start = time.perf_counter()
        self._nodes_explored = 1
        self._pruned_count = 0

        legal_moves = get_search_legal_moves(self.graph, state)
        move_scores: dict[Move, float] = {}
        for move in legal_moves:
            child = apply_search_move(self.graph, state, move)
            score = self._alphabeta_value(
                child, depth - 1, -math.inf, math.inf, use_move_ordering
            )
            move_scores[move] = score

        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 3)
        return move_scores, self._nodes_explored, self._pruned_count, elapsed_ms
