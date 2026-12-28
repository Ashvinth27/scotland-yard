"""Phase 5 tests: BFS pathfinding, transport restrictions, heuristics, and traces."""

from __future__ import annotations

from src.ai.heuristics import (
    CAPTURE_SCORE,
    TRAPPED_MR_X_SCORE,
    choose_heuristic_detective_move,
    choose_heuristic_mr_x_move,
    evaluate_detectives_state,
    evaluate_mr_x_state,
)
from src.ai.pathfinding import Pathfinder
from src.core.graph import CityGraph
from src.core.map_loader import load_default_city_map
from src.core.models import Difficulty, GameMode, NodeInfo, Player, Role, Transport
from src.core.rules import RulesEngine
from src.engine.game_controller import GameController


def _make_disconnected_and_restricted_graph() -> CityGraph:
    """Small graph with a Metro-only bridge, a Bus shortcut, and an island node."""
    g = CityGraph("BFSTest")
    for nid in range(1, 7):
        g.add_node(NodeInfo(nid, f"N{nid}", "D1" if nid <= 4 else "D2", nid * 40, 100))

    # Component 1: 1 --TAXI-- 2 --TAXI-- 3 --METRO-- 4, plus 1 --BUS-- 4 (1-hop shortcut)
    g.add_edge(1, 2, Transport.TAXI)
    g.add_edge(2, 3, Transport.TAXI)
    g.add_edge(3, 4, Transport.METRO)
    g.add_edge(1, 4, Transport.BUS)

    # Disconnected island component: 5 --TAXI-- 6
    g.add_edge(5, 6, Transport.TAXI)
    return g


def test_bfs_shortest_paths_known_examples() -> None:
    """Verify BFS computes exact shortest hop counts and valid paths."""
    nv_graph = load_default_city_map()
    pf = Pathfinder(nv_graph)

    # Known New Veridian Metro route: Node 2 -> Node 11 -> Node 29 -> Node 34 (3 hops)
    assert pf.distance(2, 2) == 0
    assert pf.distance(2, 11) == 1
    assert pf.distance(2, 29) == 2
    assert pf.distance(2, 34) == 3

    path = pf.bfs_shortest_path(2, 34, allowed_transports={Transport.METRO})
    assert path is not None
    assert len(path) == 3
    assert all(step.transport == Transport.METRO for step in path)
    assert path[-1].destination == 34

    # Verify every step in the returned path is an actual edge in CityGraph.
    cursor = 2
    for step in path:
        assert nv_graph.has_edge(cursor, step.destination, step.transport)
        cursor = step.destination
    assert cursor == 34


def test_bfs_transport_restrictions_tickets_and_unreachable() -> None:
    """Test ticket-constrained BFS, blocked nodes, and unreachable islands."""
    g = _make_disconnected_and_restricted_graph()
    pf = Pathfinder(g)

    # Unreachable component (1 -> 5)
    assert pf.distance(1, 5) is None
    assert pf.bfs_shortest_path(1, 5) is None

    # With 1 BUS ticket, 1 -> 4 takes 1 hop via BUS.
    bus_path = pf.bfs_shortest_path(
        1, 4, tickets={Transport.TAXI: 5, Transport.BUS: 1, Transport.METRO: 1}
    )
    assert bus_path is not None
    assert len(bus_path) == 1
    assert bus_path[0].transport == Transport.BUS

    # With 0 BUS tickets but 2 TAXI + 1 METRO, 1 -> 2 -> 3 -> 4 takes 3 hops.
    no_bus_path = pf.bfs_shortest_path(
        1, 4, tickets={Transport.TAXI: 2, Transport.BUS: 0, Transport.METRO: 1}
    )
    assert no_bus_path is not None
    assert [m.destination for m in no_bus_path] == [2, 3, 4]
    assert [m.transport for m in no_bus_path] == [
        Transport.TAXI,
        Transport.TAXI,
        Transport.METRO,
    ]

    # With 0 BUS and 0 METRO tickets, node 4 is unreachable from node 1!
    assert (
        pf.bfs_shortest_path(
            1, 4, tickets={Transport.TAXI: 10, Transport.BUS: 0, Transport.METRO: 0}
        )
        is None
    )

    # Blocked intermediate node (node 2 blocked) prevents TAXI-only path 1 -> 3.
    assert (
        pf.bfs_shortest_path(
            1, 3, allowed_transports={Transport.TAXI}, blocked_nodes={2}
        )
        is None
    )


def test_distances_to_belief_hypotheses() -> None:
    """Detective distance calculations work directly on belief hypothesis maps."""
    nv_graph = load_default_city_map()
    pf = Pathfinder(nv_graph)

    hypotheses = {20: 0.6, 34: 0.4}
    dists = pf.distances_to_hypotheses(detective_pos=8, hypotheses=hypotheses)
    assert dists[20] == 1  # 8 -> 20 directly (TAXI/BUS/METRO)
    assert dists[34] == 3  # 8 -> 20 -> 26 -> 34 via METRO (or 8 -> 16 -> 29 -> 34)

    # With 0 BUS and 0 METRO tickets, 8 -> 34 requires a longer TAXI-only route (> 3 hops)
    taxi_only_dists = pf.distances_to_hypotheses(
        detective_pos=8,
        hypotheses=hypotheses,
        tickets={Transport.TAXI: 10, Transport.BUS: 0, Transport.METRO: 0},
    )
    assert taxi_only_dists[20] == 1
    assert taxi_only_dists[34] is not None and taxi_only_dists[34] > 3


def test_mr_x_heuristic_controlled_scenarios() -> None:
    """Mr. X heuristic must value distance, mobility, tickets, and penalize traps."""
    nv_graph = load_default_city_map()
    pf = Pathfinder(nv_graph)
    full_tickets = {Transport.TAXI: 8, Transport.BUS: 5, Transport.METRO: 4}

    # Captured state
    assert (
        evaluate_mr_x_state(nv_graph, pf, 16, [4, 16, 31], full_tickets)
        == -CAPTURE_SCORE
    )

    # Trapped state (0 usable tickets)
    empty_tickets = {Transport.TAXI: 0, Transport.BUS: 0, Transport.METRO: 0}
    assert (
        evaluate_mr_x_state(nv_graph, pf, 25, [4, 16, 31], empty_tickets)
        == TRAPPED_MR_X_SCORE
    )

    # Far Metro hub (node 20) vs dangerous 1-step-away node (node 13 next to D2 at 16)
    safe_score = evaluate_mr_x_state(nv_graph, pf, 26, [4, 11, 16], full_tickets)
    danger_score = evaluate_mr_x_state(nv_graph, pf, 13, [4, 11, 16], full_tickets)
    assert safe_score > danger_score

    # More tickets / transport flexibility scores higher at the same position
    low_tickets = {Transport.TAXI: 2, Transport.BUS: 0, Transport.METRO: 0}
    assert evaluate_mr_x_state(nv_graph, pf, 20, [4, 11, 31], full_tickets) > evaluate_mr_x_state(
        nv_graph, pf, 20, [4, 11, 31], low_tickets
    )


def test_detective_heuristic_controlled_scenarios() -> None:
    """Detective heuristic rewards proximity, containment, and district coverage."""
    nv_graph = load_default_city_map()
    pf = Pathfinder(nv_graph)
    hyps = {20: 1.0}

    # Closer and surrounding node 20 beats far away clumped detectives
    close_surround = evaluate_detectives_state(nv_graph, pf, [8, 19, 23], hyps)
    far_clumped = evaluate_detectives_state(nv_graph, pf, [1, 2, 4], hyps)
    assert close_surround > far_clumped

    # Spread across 3 districts beats clumping in 1 district at similar distance
    spread_score = evaluate_detectives_state(nv_graph, pf, [8, 16, 28], {20: 0.5, 29: 0.5})
    clumped_score = evaluate_detectives_state(nv_graph, pf, [1, 2, 4], {20: 0.5, 29: 0.5})
    assert spread_score > clumped_score

    # Guaranteed capture on a 1.0-probability node yields CAPTURE_SCORE
    assert evaluate_detectives_state(nv_graph, pf, [8, 20, 31], {20: 1.0}) == CAPTURE_SCORE


def test_heuristic_decisions_legal_and_detective_never_reads_secret() -> None:
    """AI decisions always pick legal moves and Detective AI ignores hidden Mr. X pos."""
    nv_graph = load_default_city_map()
    pf = Pathfinder(nv_graph)

    # Game 1: Mr. X hidden at node 1
    ctrl1 = GameController(nv_graph)
    state1 = ctrl1.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=2,
        detective_starts=(4, 16, 31),
    )
    # Test Mr. X heuristic decision & trace
    x_trace = choose_heuristic_mr_x_move(
        nv_graph, pf, state1.mr_x, list(state1.detective_positions)
    )
    assert x_trace.chosen_move in RulesEngine.get_legal_moves(
        nv_graph, state1.mr_x, state1.detective_positions
    )
    assert len(x_trace.candidates) >= 1
    assert x_trace.nodes_explored >= len(x_trace.candidates)
    assert x_trace.reason_summary

    # Move Mr. X hidden to node 1 in Game 1 (via TAXI)
    ctrl1.apply_move(next(m for m in ctrl1.get_legal_moves_for_current_player() if m.destination == 1))

    # Game 2: Identical detective starts & TAXI log, but Mr. X hidden at node 3!
    ctrl2 = GameController(nv_graph)
    ctrl2.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=2,
        detective_starts=(4, 16, 31),
    )
    ctrl2.apply_move(next(m for m in ctrl2.get_legal_moves_for_current_player() if m.destination == 3))

    view1 = ctrl1.get_public_view()
    view2 = ctrl2.get_public_view()
    assert view1 == view2  # Public views are identical despite different secret positions (1 vs 3)!

    shared_hyps = {1: 0.34, 3: 0.33, 5: 0.33}
    det1_game1 = ctrl1.state.detectives[0]  # type: ignore[union-attr]
    det1_game2 = ctrl2.state.detectives[0]  # type: ignore[union-attr]

    trace1 = choose_heuristic_detective_move(nv_graph, pf, det1_game1, view1, shared_hyps)
    trace2 = choose_heuristic_detective_move(nv_graph, pf, det1_game2, view2, shared_hyps)

    assert trace1.chosen_move == trace2.chosen_move
    assert trace1.candidates == trace2.candidates
    assert trace1.chosen_move in RulesEngine.get_legal_moves(
        nv_graph, det1_game1, ctrl1.state.detective_positions  # type: ignore[union-attr]
    )
