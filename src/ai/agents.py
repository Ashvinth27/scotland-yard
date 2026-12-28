"""Difficulty-tiered AI agents for Mr. X and Detectives.

Difficulty Summary:
- Easy:
  * Mr. X: Basic 1-ply distance + neighbor degree heuristic; avoids stranding
    himself without tickets, but has no trap lookahead.
  * Detectives: Independent 1-step BFS toward the highest-probability belief node
    (falling back to last revealed position if belief information is unavailable).
- Medium:
  * Mr. X: Multi-factor BFS & mobility heuristic (2-step reach, ticket flexibility,
    and trap penalties).
  * Detectives: Full belief-state heuristic combining expected distance, open-exit
    containment, district coverage, and teammate spread coordination.
- Hard:
  * Mr. X: Move-ordered Alpha-Beta Minimax (Depth 5) over SearchState.
  * Detectives: Multi-hypothesis move-ordered Alpha-Beta Minimax (Depth 4) over
    PublicGameView + top-3 BeliefState hypotheses, combined via normalized
    belief-weighted expected value.

Information Security:
Detective AI methods accept ONLY `PublicGameView` (never `GameState` or hidden
`mr_x` state), guaranteeing zero hidden-information leakage.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from dataclasses import replace

from src import config
from src.ai.decision_trace import AIDecisionTrace, CandidateEvaluation
from src.ai.heuristics import (
    UNREACHABLE_DISTANCE,
    choose_heuristic_detective_move,
    choose_heuristic_mr_x_move,
)
from src.ai.minimax import MinimaxSolver, SearchState
from src.ai.pathfinding import Pathfinder
from src.core.graph import CityGraph
from src.core.models import Difficulty, Move, Player, Role, Transport
from src.core.rules import RulesEngine
from src.engine.game_state import GameState, PublicGameView


class AIAgentManager:
    """Dispatches legal AI moves and decision traces for both roles & difficulties."""

    def __init__(self, graph: CityGraph, pathfinder: Pathfinder | None = None) -> None:
        self.graph = graph
        self.pathfinder = pathfinder if pathfinder is not None else Pathfinder(graph)
        self.solver = MinimaxSolver(self.graph, self.pathfinder)

    def choose_mr_x_move(self, state: GameState) -> AIDecisionTrace:
        """Choose a legal move for AI-controlled Mr. X based on match difficulty."""
        if state.is_game_over:
            raise RuntimeError("Cannot choose AI move after game is over.")
        if state.current_player.role != Role.MR_X:
            raise RuntimeError("choose_mr_x_move called when it is not Mr. X's turn.")

        if state.difficulty == Difficulty.EASY:
            return self._choose_easy_mr_x(state)
        if state.difficulty == Difficulty.MEDIUM:
            return self._choose_medium_mr_x(state)
        return self._choose_hard_mr_x(state)

    def choose_detective_move(
        self,
        detective: Player,
        public_view: PublicGameView,
        difficulty: Difficulty,
    ) -> AIDecisionTrace:
        """Choose a legal move for an AI Detective strictly from PublicGameView."""
        if public_view.is_game_over:
            raise RuntimeError("Cannot choose AI move after game is over.")
        if detective.role != Role.DETECTIVE:
            raise RuntimeError("choose_detective_move requires a Detective player.")

        if difficulty == Difficulty.EASY:
            return self._choose_easy_detective(detective, public_view)
        if difficulty == Difficulty.MEDIUM:
            return self._choose_medium_detective(detective, public_view)
        return self._choose_hard_detective(detective, public_view)

    # ------------------------------------------------------------------
    # Mr. X Policies (Easy / Medium / Hard)
    # ------------------------------------------------------------------

    def _choose_easy_mr_x(self, state: GameState) -> AIDecisionTrace:
        """Easy Mr. X: basic 1-ply distance + node degree heuristic."""
        start = time.perf_counter()
        det_positions = state.detective_positions
        legal_moves = RulesEngine.get_legal_moves(
            self.graph, state.mr_x, det_positions
        )
        if not legal_moves:
            raise ValueError("Mr. X has no legal moves available.")

        evaluations: list[CandidateEvaluation] = []
        for move in legal_moves:
            min_dist = min(
                (
                    d
                    if (d := self.pathfinder.distance(move.destination, dp)) is not None
                    else UNREACHABLE_DISTANCE
                )
                for dp in det_positions
            )
            degree = len(self.graph.get_neighbor_ids(move.destination))
            score = 10.0 * min_dist + 1.5 * degree - self._stranding_penalty(state, move)
            dest_name = self.graph.get_node(move.destination).name
            evaluations.append(
                CandidateEvaluation(
                    move=move,
                    score=round(score, 2),
                    notes=f"{dest_name} ({move.transport.value}) | min_d={min_dist}, deg={degree}",
                )
            )

        evaluations.sort(
            key=lambda c: (-c.score, c.move.destination, c.move.transport.value)
        )
        best = evaluations[0]
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 3)
        dest_name = self.graph.get_node(best.move.destination).name

        return AIDecisionTrace(
            actor_id=state.mr_x.id,
            actor_name=state.mr_x.name,
            algorithm_used="Easy: 1-Ply Basic Distance Heuristic",
            search_depth=1,
            nodes_explored=len(evaluations),
            pruned_count=0,
            candidates=tuple(evaluations[:5]),
            chosen_move=best.move,
            reason_summary=(
                f"Easy AI selected {dest_name} (Node {best.move.destination}) via "
                f"{best.move.transport.value} based on immediate detective distance."
            ),
            elapsed_ms=elapsed_ms,
        )

    def _choose_medium_mr_x(self, state: GameState) -> AIDecisionTrace:
        """Medium Mr. X: BFS reachability + multi-factor mobility/ticket heuristic."""
        trace = choose_heuristic_mr_x_move(
            self.graph,
            self.pathfinder,
            state.mr_x,
            list(state.detective_positions),
            rounds_left=state.max_rounds - state.round_num,
            stranding_penalty=config.MR_X_STRANDING_PENALTY["MEDIUM"],
        )
        return replace(
            trace,
            algorithm_used="Medium: BFS & Multi-Factor Mobility Heuristic",
        )

    def _choose_hard_mr_x(self, state: GameState) -> AIDecisionTrace:
        """Hard Mr. X: Move-ordered Alpha-Beta Minimax (Depth 5)."""
        search_state = SearchState(
            mr_x_pos=state.mr_x.position,
            detective_positions=tuple(d.position for d in state.detectives),
            mr_x_tickets=SearchState._tickets_to_tuple(state.mr_x.tickets),
            detective_tickets=tuple(
                SearchState._tickets_to_tuple(d.tickets) for d in state.detectives
            ),
            turn_idx=0,
            round_num=state.round_num,
            max_rounds=state.max_rounds,
        )
        result = self.solver.alphabeta(
            search_state,
            depth=config.HARD_MR_X_DEPTH,
            use_move_ordering=True,
        )
        assert result.best_move is not None
        dest_name = self.graph.get_node(result.best_move.destination).name
        reason = (
            f"Hard Alpha-Beta (Depth {result.depth}) chose {dest_name} "
            f"(Node {result.best_move.destination}) via {result.best_move.transport.value} "
            f"[score {result.score:.2f}, explored {result.nodes_explored} nodes, "
            f"pruned {result.pruned_count} branches]."
        )
        return result.to_decision_trace(
            actor_id=state.mr_x.id,
            actor_name=state.mr_x.name,
            algorithm_used="Hard: Alpha-Beta Minimax (Move-Ordered)",
            reason_summary=reason,
        )

    def _stranding_penalty(self, state: GameState, move: Move) -> float:
        """Penalise moves after which Mr. X's tickets cannot last the match."""
        tickets = dict(state.mr_x.tickets)
        tickets[move.transport] -= 1
        endurance = self.pathfinder.ticket_endurance(move.destination, tickets)
        shortfall = max(0, state.max_rounds - state.round_num - endurance)
        return config.MR_X_STRANDING_PENALTY[state.difficulty.value] * shortfall

    # ------------------------------------------------------------------
    # Detective Policies (Easy / Medium / Hard) — Strict PublicGameView Only
    # ------------------------------------------------------------------

    def _resolve_primary_target(self, public_view: PublicGameView) -> tuple[int, str]:
        """Pick primary target node from BeliefState, falling back to reveal history."""
        if public_view.belief_state is not None:
            target = public_view.belief_state.get_highest_probability_node()
            prob = public_view.belief_state.probability_at(target)
            return target, f"top belief Node {target} ({prob:.1%})"

        if public_view.revealed_mr_x_position is not None:
            pos = public_view.revealed_mr_x_position
            return pos, f"revealed Node {pos}"

        if public_view.reveal_history:
            _, pos = public_view.reveal_history[-1]
            return pos, f"last revealed Node {pos}"

        det_set = {d.position for d in public_view.detectives}
        fallback = next(n for n in sorted(self.graph.nodes) if n not in det_set)
        return fallback, f"fallback Node {fallback}"

    def _choose_easy_detective(
        self, detective: Player, public_view: PublicGameView
    ) -> AIDecisionTrace:
        """Easy Detective: basic 1-step spatial & Taxi pursuit toward top belief target."""
        start = time.perf_counter()
        det_positions = {d.position for d in public_view.detectives}
        legal_moves = RulesEngine.get_legal_moves(self.graph, detective, det_positions)
        if not legal_moves:
            raise ValueError(f"{detective.name} has no legal moves available.")

        target, target_desc = self._resolve_primary_target(public_view)
        target_node = self.graph.get_node(target)
        teammate_nodes = [
            self.graph.get_node(d.position)
            for d in public_view.detectives
            if d.id != detective.id
        ]

        evaluations: list[CandidateEvaluation] = []
        for move in legal_moves:
            dest_node = self.graph.get_node(move.destination)
            # Capture / exact belief target wins immediately; otherwise Easy detectives
            # use naive local proximity + Taxi preference and fail to fan out across flanks
            # (tending to cluster near teammates instead of surrounding Mr. X).
            if move.destination == target:
                score = 2000.0
            else:
                spatial_dist = math.hypot(
                    dest_node.x - target_node.x, dest_node.y - target_node.y
                )
                teammate_dist = (
                    min(
                        math.hypot(dest_node.x - td.x, dest_node.y - td.y)
                        for td in teammate_nodes
                    )
                    if teammate_nodes
                    else 0.0
                )
                score = -0.25 * spatial_dist - 0.45 * teammate_dist
                if move.transport == Transport.TAXI:
                    score += 250.0
                elif move.transport == Transport.BUS:
                    score -= 150.0
                elif move.transport == Transport.METRO:
                    score -= 450.0

            evaluations.append(
                CandidateEvaluation(
                    move=move,
                    score=round(score, 2),
                    notes=f"{dest_node.name} ({move.transport.value}) | score={score:.1f}",
                )
            )

        evaluations.sort(
            key=lambda c: (-c.score, c.move.destination, c.move.transport.value)
        )
        best = evaluations[0]
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 3)
        dest_name = self.graph.get_node(best.move.destination).name

        return AIDecisionTrace(
            actor_id=detective.id,
            actor_name=detective.name,
            algorithm_used="Easy: 1-Step Spatial & Taxi Pursuit",
            search_depth=1,
            nodes_explored=len(evaluations),
            pruned_count=0,
            candidates=tuple(evaluations[:5]),
            chosen_move=best.move,
            reason_summary=(
                f"{detective.name} approached {target_desc} via "
                f"{dest_name} ({best.move.transport.value})."
            ),
            elapsed_ms=elapsed_ms,
        )

    def _choose_medium_detective(
        self, detective: Player, public_view: PublicGameView
    ) -> AIDecisionTrace:
        """Medium Detective: full BeliefState heuristic with coordination & containment."""
        hyps = (
            public_view.belief_state.probabilities
            if public_view.belief_state is not None
            else None
        )
        trace = choose_heuristic_detective_move(
            self.graph,
            self.pathfinder,
            detective,
            public_view,
            hypotheses=hyps,
        )
        return replace(
            trace,
            algorithm_used="Medium: BFS & Belief-State Coordination Heuristic",
        )

    def _choose_hard_detective(
        self, detective: Player, public_view: PublicGameView
    ) -> AIDecisionTrace:
        """Hard Detective: Multi-hypothesis Alpha-Beta Minimax combined via expected value.

        Evaluates each of the top-K (K=3) belief hypotheses independently at
        `HARD_DETECTIVE_DEPTH` using move-ordered Alpha-Beta pruning, then picks
        the move minimizing expected Mr. X utility across those normalized hypotheses.
        """
        start = time.perf_counter()
        det_positions = {d.position for d in public_view.detectives}
        legal_moves = RulesEngine.get_legal_moves(self.graph, detective, det_positions)
        if not legal_moves:
            raise ValueError(f"{detective.name} has no legal moves available.")

        if public_view.belief_state is not None:
            raw_hyps = public_view.belief_state.get_top_hypotheses(
                k=config.HARD_DETECTIVE_BELIEF_TOP_K
            )
        else:
            fallback_node, _ = self._resolve_primary_target(public_view)
            raw_hyps = [(fallback_node, 1.0)]

        # Normalize probabilities over the selected top-K hypotheses so weights sum to 1.0.
        valid_hyps = [(n, p) for n, p in raw_hyps if n not in det_positions and p > 0.0]
        if not valid_hyps:
            return self._choose_medium_detective(detective, public_view)

        weight_sum = sum(p for _, p in valid_hyps)
        normalized_hyps = [(n, p / weight_sum) for n, p in valid_hyps]

        expected_mr_x_scores: dict[Move, float] = defaultdict(float)
        total_nodes_explored = 0
        total_pruned = 0

        det_turn_idx = next(
            i + 1 for i, d in enumerate(public_view.detectives) if d.id == detective.id
        )

        for h_node, weight in normalized_hyps:
            hyp_state = SearchState.from_public_view(
                self.graph,
                public_view,
                hypothesized_mr_x_pos=h_node,
                turn_idx=det_turn_idx,
            )
            move_scores, nodes, pruned, _ = self.solver.evaluate_all_root_moves_alphabeta(
                hyp_state,
                depth=config.HARD_DETECTIVE_DEPTH,
                use_move_ordering=True,
            )
            total_nodes_explored += nodes
            total_pruned += pruned

            for move in legal_moves:
                expected_mr_x_scores[move] += weight * move_scores[move]

        # Detectives minimize Mr. X's expected score (equivalently maximize -expected_mr_x_score).
        evaluations: list[CandidateEvaluation] = []
        for move in legal_moves:
            det_utility = -expected_mr_x_scores[move]
            dest_name = self.graph.get_node(move.destination).name
            evaluations.append(
                CandidateEvaluation(
                    move=move,
                    score=round(det_utility, 2),
                    notes=f"{dest_name} ({move.transport.value}) | EV_det={det_utility:.2f}",
                )
            )

        evaluations.sort(
            key=lambda c: (-c.score, c.move.destination, c.move.transport.value)
        )
        best = evaluations[0]
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 3)

        hyp_summary = ", ".join(f"N{n} ({w:.0%})" for n, w in normalized_hyps)
        dest_name = self.graph.get_node(best.move.destination).name
        reason = (
            f"Hard Alpha-Beta (Depth {config.HARD_DETECTIVE_DEPTH}) evaluated hypotheses "
            f"[{hyp_summary}] via expected value; selected {dest_name} "
            f"(Node {best.move.destination}, {best.move.transport.value}) "
            f"[EV {best.score:.2f}, explored {total_nodes_explored} nodes, pruned {total_pruned}]."
        )

        return AIDecisionTrace(
            actor_id=detective.id,
            actor_name=detective.name,
            algorithm_used="Hard: Multi-Hypothesis Alpha-Beta Minimax (Expected Value)",
            search_depth=config.HARD_DETECTIVE_DEPTH,
            nodes_explored=total_nodes_explored,
            pruned_count=total_pruned,
            candidates=tuple(evaluations[:5]),
            chosen_move=best.move,
            reason_summary=reason,
            elapsed_ms=elapsed_ms,
        )
