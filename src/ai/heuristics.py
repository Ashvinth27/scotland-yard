"""Heuristic evaluation functions and 1-ply decision helpers for Mr. X and Detectives.

All evaluations are deterministic, independent of Pygame, and strictly respect
the PublicGameView information boundary (Detective heuristics never access
Mr. X's hidden position).
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence

from src.ai.decision_trace import AIDecisionTrace, CandidateEvaluation
from src.ai.pathfinding import Pathfinder
from src.core.graph import CityGraph
from src.core.models import Move, Player, Transport
from src.core.rules import RulesEngine
from src.engine.game_state import PublicGameView

UNREACHABLE_DISTANCE = 20
CAPTURE_SCORE = 10000.0
TRAPPED_MR_X_SCORE = -9000.0


def evaluate_mr_x_state(
    graph: CityGraph,
    pathfinder: Pathfinder,
    mr_x_pos: int,
    detective_positions: Sequence[int],
    mr_x_tickets: Mapping[Transport, int],
) -> float:
    """Score a board state from Mr. X's perspective (higher is safer/better)."""
    det_set = set(detective_positions)
    if mr_x_pos in det_set:
        return -CAPTURE_SCORE

    # Legal immediate escape destinations considering Mr. X's remaining tickets.
    immediate_exits: set[int] = set()
    usable_transports: set[Transport] = set()
    for edge in graph.get_neighbors(mr_x_pos):
        if edge.target in det_set:
            continue
        if mr_x_tickets.get(edge.transport, 0) > 0:
            immediate_exits.add(edge.target)
            usable_transports.add(edge.transport)

    if not immediate_exits:
        return TRAPPED_MR_X_SCORE

    # 1. Distance from detectives (min distance is critical to avoid capture).
    distances = [
        d if (d := pathfinder.distance(mr_x_pos, det_pos)) is not None else UNREACHABLE_DISTANCE
        for det_pos in detective_positions
    ]
    min_dist = min(distances) if distances else UNREACHABLE_DISTANCE
    avg_dist = (sum(distances) / len(distances)) if distances else float(UNREACHABLE_DISTANCE)

    # 2. Escape route availability (1-step exits and 2-step reachable area).
    two_step_reach = len(
        pathfinder.reachable_within(
            mr_x_pos,
            max_steps=2,
            tickets=mr_x_tickets,
            blocked_nodes=det_set,
        )
    )

    # 3. Remaining ticket flexibility (value transport diversity and express reserves).
    taxi_left = mr_x_tickets.get(Transport.TAXI, 0)
    bus_left = mr_x_tickets.get(Transport.BUS, 0)
    metro_left = mr_x_tickets.get(Transport.METRO, 0)
    active_ticket_types = sum(1 for c in (taxi_left, bus_left, metro_left) if c > 0)
    ticket_score = (
        4.0 * active_ticket_types
        + 1.5 * min(taxi_left, 5)
        + 2.0 * min(bus_left, 4)
        + 3.0 * min(metro_left, 3)
    )

    # 4. Trap / capture risk penalties.
    trap_penalty = 0.0
    if min_dist <= 1:
        trap_penalty += 150.0
    elif min_dist == 2:
        trap_penalty += 35.0

    if len(immediate_exits) <= 1:
        trap_penalty += 80.0
    elif len(immediate_exits) == 2:
        trap_penalty += 15.0

    # Extra bonus if Mr. X currently sits on a node with Metro/Bus flexibility.
    hub_bonus = 6.0 if Transport.METRO in usable_transports else (
        3.0 if Transport.BUS in usable_transports else 0.0
    )

    return (
        28.0 * min_dist
        + 6.0 * avg_dist
        + 9.0 * len(immediate_exits)
        + 1.5 * two_step_reach
        + ticket_score
        + hub_bonus
        - trap_penalty
    )


def evaluate_detectives_state(
    graph: CityGraph,
    pathfinder: Pathfinder,
    detective_positions: Sequence[int],
    hypotheses: Mapping[int, float],
) -> float:
    """Score a board state from the Detectives' perspective (higher is better).

    Information Security: Accepts ONLY detective positions and probabilistic
    belief hypotheses—never the hidden Mr. X node.
    """
    valid_hyps = [(node, prob) for node, prob in hypotheses.items() if prob > 0.0]
    if not valid_hyps:
        raise ValueError("Detective evaluation requires at least one positive belief hypothesis.")

    total_weight = sum(prob for _, prob in valid_hyps)
    normalized_hyps = [(node, prob / total_weight) for node, prob in valid_hyps]

    det_set = set(detective_positions)
    belief_score = 0.0
    closest_expected_dist = 0.0

    for h_node, prob in normalized_hyps:
        if h_node in det_set and prob >= 0.999:
            return CAPTURE_SCORE

        dists = [
            d if (d := pathfinder.distance(det_pos, h_node)) is not None else UNREACHABLE_DISTANCE
            for det_pos in detective_positions
        ]
        min_d = min(dists) if dists else UNREACHABLE_DISTANCE
        avg_d = (sum(dists) / len(dists)) if dists else float(UNREACHABLE_DISTANCE)
        closest_expected_dist += prob * min_d

        # Restricting Mr. X's open escape neighbors around hypothesis h_node.
        open_exits = sum(
            1 for nbr in graph.get_neighbor_ids(h_node) if nbr not in det_set
        )
        # Additional bonus if detectives cover adjacent ring around h_node.
        adjacent_detectives = sum(
            1 for det_pos in detective_positions if det_pos in graph.get_neighbor_ids(h_node)
        )

        capture_bonus = 60.0 if h_node in det_set else 0.0
        belief_score += prob * (
            -35.0 * min_d
            - 10.0 * avg_d
            - 12.0 * open_exits
            + 14.0 * adjacent_detectives
            + capture_bonus
        )

    # Coordination & area coverage across the detective team.
    distinct_districts = len({graph.get_node(pos).district for pos in detective_positions})
    district_coverage_bonus = 10.0 * distinct_districts

    spread_score = 0.0
    for i in range(len(detective_positions)):
        for j in range(i + 1, len(detective_positions)):
            pair_dist = pathfinder.distance(detective_positions[i], detective_positions[j])
            d_ij = pair_dist if pair_dist is not None else UNREACHABLE_DISTANCE
            # Reward moderate spacing (2-4 hops) and discourage clumping on the exact same corridor
            # unless detectives are closing within 1 hop of the target.
            spread_score += 3.5 * min(d_ij, 4)
            if d_ij <= 1 and closest_expected_dist > 1.5:
                spread_score -= 12.0

    return belief_score + district_coverage_bonus + spread_score


def choose_heuristic_mr_x_move(
    graph: CityGraph,
    pathfinder: Pathfinder,
    mr_x: Player,
    detective_positions: Sequence[int],
    rounds_left: int = 0,
    stranding_penalty: float = 0.0,
) -> AIDecisionTrace:
    """Select the highest-scoring legal 1-ply move for Mr. X with explanation trace.

    `rounds_left` is how many moves Mr. X still needs after this one; candidates
    whose remaining tickets cannot cover them lose `stranding_penalty` per round.
    """
    start_time = time.perf_counter()
    det_set = set(detective_positions)
    legal_moves = RulesEngine.get_legal_moves(graph, mr_x, det_set)
    if not legal_moves:
        raise ValueError("Mr. X has no legal moves available.")

    evaluations: list[CandidateEvaluation] = []
    for move in legal_moves:
        next_tickets = dict(mr_x.tickets)
        next_tickets[move.transport] -= 1
        score = evaluate_mr_x_state(
            graph=graph,
            pathfinder=pathfinder,
            mr_x_pos=move.destination,
            detective_positions=detective_positions,
            mr_x_tickets=next_tickets,
        )
        if stranding_penalty:
            endurance = pathfinder.ticket_endurance(move.destination, next_tickets)
            score -= stranding_penalty * max(0, rounds_left - endurance)
        dest_node = graph.get_node(move.destination)
        min_d = min(
            (d if (d := pathfinder.distance(move.destination, dp)) is not None else UNREACHABLE_DISTANCE)
            for dp in detective_positions
        )
        notes = f"{dest_node.name} ({move.transport.value}) | min dist={min_d}"
        evaluations.append(CandidateEvaluation(move=move, score=round(score, 2), notes=notes))

    evaluations.sort(
        key=lambda c: (-c.score, c.move.destination, c.move.transport.value)
    )
    best = evaluations[0]
    elapsed_ms = (time.perf_counter() - start_time) * 1000.0
    dest_name = graph.get_node(best.move.destination).name
    reason = (
        f"Selected {dest_name} (Node {best.move.destination}) via {best.move.transport.value} "
        f"[score {best.score:.2f}] to maximize distance and escape mobility."
    )

    return AIDecisionTrace(
        actor_id=mr_x.id,
        actor_name=mr_x.name,
        algorithm_used="1-Ply Heuristic (BFS + Mobility)",
        search_depth=1,
        nodes_explored=len(evaluations),
        pruned_count=0,
        candidates=tuple(evaluations[:5]),
        chosen_move=best.move,
        reason_summary=reason,
        elapsed_ms=round(elapsed_ms, 3),
    )


def _resolve_fallback_hypotheses(
    graph: CityGraph,
    public_view: PublicGameView,
    hypotheses: Mapping[int, float] | None,
) -> dict[int, float]:
    """Use supplied belief hypotheses, falling back to last reveal or non-detective nodes."""
    if hypotheses:
        positive = {n: p for n, p in hypotheses.items() if p > 0.0}
        if positive:
            return positive

    if public_view.revealed_mr_x_position is not None:
        return {public_view.revealed_mr_x_position: 1.0}
    if public_view.reveal_history:
        _, last_node = public_view.reveal_history[-1]
        return {last_node: 1.0}

    det_set = {d.position for d in public_view.detectives}
    candidates = [n for n in graph.nodes if n not in det_set]
    uniform = 1.0 / len(candidates)
    return {n: uniform for n in candidates}


def choose_heuristic_detective_move(
    graph: CityGraph,
    pathfinder: Pathfinder,
    detective: Player,
    public_view: PublicGameView,
    hypotheses: Mapping[int, float] | None = None,
) -> AIDecisionTrace:
    """Select the highest-scoring legal 1-ply move for a detective using PublicGameView only."""
    start_time = time.perf_counter()
    det_positions = [d.position for d in public_view.detectives]
    legal_moves = RulesEngine.get_legal_moves(graph, detective, set(det_positions))
    if not legal_moves:
        raise ValueError(f"{detective.name} has no legal moves available.")

    active_hyps = _resolve_fallback_hypotheses(graph, public_view, hypotheses)
    top_target = min(
        active_hyps.keys(),
        key=lambda node_id: (-active_hyps[node_id], node_id),
    )

    det_idx = next(
        i for i, d in enumerate(public_view.detectives) if d.id == detective.id
    )

    evaluations: list[CandidateEvaluation] = []
    for move in legal_moves:
        simulated_positions = list(det_positions)
        simulated_positions[det_idx] = move.destination
        score = evaluate_detectives_state(
            graph=graph,
            pathfinder=pathfinder,
            detective_positions=simulated_positions,
            hypotheses=active_hyps,
        )
        dest_node = graph.get_node(move.destination)
        dist_to_top = pathfinder.distance(move.destination, top_target)
        notes = f"{dest_node.name} ({move.transport.value}) | dist to N{top_target}={dist_to_top}"
        evaluations.append(CandidateEvaluation(move=move, score=round(score, 2), notes=notes))

    evaluations.sort(
        key=lambda c: (-c.score, c.move.destination, c.move.transport.value)
    )
    best = evaluations[0]
    elapsed_ms = (time.perf_counter() - start_time) * 1000.0
    dest_name = graph.get_node(best.move.destination).name
    reason = (
        f"Moved {detective.name} to {dest_name} (Node {best.move.destination}) via "
        f"{best.move.transport.value} [score {best.score:.2f}] targeting belief Node {top_target}."
    )

    return AIDecisionTrace(
        actor_id=detective.id,
        actor_name=detective.name,
        algorithm_used="1-Ply BFS & Belief Heuristic",
        search_depth=1,
        nodes_explored=len(evaluations),
        pruned_count=0,
        candidates=tuple(evaluations[:5]),
        chosen_move=best.move,
        reason_summary=reason,
        elapsed_ms=round(elapsed_ms, 3),
    )
