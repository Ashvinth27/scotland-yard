"""Phase 6 tests: Minimax, Alpha-Beta equivalence, move ordering, and legality."""

from __future__ import annotations

import pytest

from src.ai.heuristics import CAPTURE_SCORE
from src.ai.minimax import (
    MinimaxSolver,
    SearchState,
    apply_search_move,
    get_search_legal_moves,
)
from src.ai.pathfinding import Pathfinder
from src.core.graph import CityGraph
from src.core.map_loader import load_default_city_map
from src.core.models import Difficulty, GameMode, Move, NodeInfo, Role, Transport
from src.core.rules import RulesEngine
from src.engine.game_controller import GameController


def _make_tactical_graph() -> CityGraph:
    """Small deterministic graph for testing exact capture and escape trees."""
    g = CityGraph("TacticalMini")
    for nid in range(1, 7):
        g.add_node(NodeInfo(nid, f"N{nid}", "D1" if nid <= 3 else "D2", nid * 40, 100))

    # 1 -- 2 -- 3 -- 4 (TAXI)
    #      |         |
    #      5 -- 6 ---+ (TAXI / BUS)
    g.add_edge(1, 2, Transport.TAXI)
    g.add_edge(2, 3, Transport.TAXI)
    g.add_edge(3, 4, Transport.TAXI)
    g.add_edge(2, 5, Transport.TAXI)
    g.add_edge(5, 6, Transport.BUS)
    g.add_edge(4, 6, Transport.TAXI)
    return g


def test_max_and_min_decision_behavior() -> None:
    """MAX (Mr. X) avoids imminent capture while MIN (Detectives) captures immediately."""
    g = _make_tactical_graph()
    pf = Pathfinder(g)
    solver = MinimaxSolver(g, pf)

    # MIN (Detective 1 at node 2) can capture hypothesized Mr. X at node 3 in 1 step.
    min_capture_state = SearchState(
        mr_x_pos=3,
        detective_positions=(2, 5, 6),
        mr_x_tickets=(5, 5, 5),
        detective_tickets=((5, 5, 5), (5, 5, 5), (5, 5, 5)),
        turn_idx=1,  # Detective 1 turn (MIN)
        round_num=5,
        max_rounds=20,
    )
    min_res = solver.alphabeta(min_capture_state, depth=3)
    assert min_res.best_move == Move("detective_1", 3, Transport.TAXI)
    assert min_res.score <= -CAPTURE_SCORE

    # MAX (Mr. X at node 3) with D1=1, D2=5, D3=6: node 6 is adjacent to 4, so both
    # exits lead to capture, yet MAX still chooses 4 (-10000.0) over 2 (-10001.0) to survive longer.
    delayed_capture_state = SearchState(
        mr_x_pos=3,
        detective_positions=(1, 5, 6),
        mr_x_tickets=(5, 5, 5),
        detective_tickets=((5, 5, 5), (5, 5, 5), (5, 5, 5)),
        turn_idx=0,  # Mr. X turn (MAX)
        round_num=5,
        max_rounds=20,
    )
    delay_res = solver.alphabeta(delayed_capture_state, depth=3)
    assert delay_res.best_move is not None
    assert delay_res.best_move.destination == 4
    assert delay_res.score == -CAPTURE_SCORE

    # MAX (Mr. X at node 20 on New Veridian) with D1=8 (1 step from 20!), D2=4, D3=31:
    # Moving to 19 or 23 escapes immediate capture by D1 at node 8 (non-capture score > -CAPTURE_SCORE).
    nv_graph = load_default_city_map()
    nv_pf = Pathfinder(nv_graph)
    nv_solver = MinimaxSolver(nv_graph, nv_pf)
    escape_state = SearchState(
        mr_x_pos=20,
        detective_positions=(8, 4, 31),
        mr_x_tickets=(5, 5, 5),
        detective_tickets=((5, 5, 5), (5, 5, 5), (5, 5, 5)),
        turn_idx=0,
        round_num=5,
        max_rounds=20,
    )
    max_res = nv_solver.alphabeta(escape_state, depth=3)
    assert max_res.best_move is not None
    assert max_res.score > -CAPTURE_SCORE


def test_terminal_capture_and_round20_escape_states() -> None:
    """Search handles terminal capture and Round 20 survival states accurately."""
    g = _make_tactical_graph()
    pf = Pathfinder(g)
    solver = MinimaxSolver(g, pf)

    # Round 20 last detective turn where detectives cannot reach Mr. X at node 1
    # (D1=4, D2=5, D3=6 -> none adjacent to node 1). Any legal detective move ends Round 20 -> MR_X wins!
    escape_state = SearchState(
        mr_x_pos=1,
        detective_positions=(4, 5, 6),
        mr_x_tickets=(5, 5, 5),
        detective_tickets=((5, 5, 5), (5, 5, 5), (5, 5, 5)),
        turn_idx=1,
        round_num=20,
        max_rounds=20,
    )
    res_mm = solver.minimax(escape_state, depth=4)
    res_ab = solver.alphabeta(escape_state, depth=4)
    assert res_mm.score >= CAPTURE_SCORE
    assert res_ab.score == res_mm.score


def test_minimax_and_alphabeta_exact_score_equivalence_across_depths() -> None:
    """Minimax and Alpha-Beta must return identical optimal scores across depths & states."""
    nv_graph = load_default_city_map()
    pf = Pathfinder(nv_graph)
    solver = MinimaxSolver(nv_graph, pf)

    test_states = [
        SearchState(
            mr_x_pos=20,
            detective_positions=(4, 16, 31),
            mr_x_tickets=(10, 7, 5),
            detective_tickets=((10, 8, 4), (10, 8, 4), (10, 8, 4)),
            turn_idx=0,
            round_num=1,
            max_rounds=20,
        ),
        SearchState(
            mr_x_pos=14,
            detective_positions=(10, 13, 29),
            mr_x_tickets=(6, 4, 2),
            detective_tickets=((7, 5, 2), (7, 5, 2), (7, 5, 2)),
            turn_idx=1,
            round_num=7,
            max_rounds=20,
        ),
        SearchState(
            mr_x_pos=8,
            detective_positions=(5, 7, 16),
            mr_x_tickets=(3, 1, 1),
            detective_tickets=((4, 3, 1), (4, 3, 1), (4, 3, 1)),
            turn_idx=2,
            round_num=15,
            max_rounds=20,
        ),
    ]

    for state in test_states:
        for depth in (1, 2, 3):
            mm = solver.minimax(state, depth=depth)
            ab_plain = solver.alphabeta(state, depth=depth, use_move_ordering=False)
            ab_ordered = solver.alphabeta(state, depth=depth, use_move_ordering=True)

            assert mm.score == pytest.approx(ab_plain.score, abs=1e-9)
            assert mm.score == pytest.approx(ab_ordered.score, abs=1e-9)
            assert ab_ordered.nodes_explored <= mm.nodes_explored


def test_alphabeta_prunes_branches_and_move_ordering_improves_efficiency() -> None:
    """Alpha-Beta must prune branches at depth >= 3 and track metrics cleanly."""
    nv_graph = load_default_city_map()
    pf = Pathfinder(nv_graph)
    solver = MinimaxSolver(nv_graph, pf)

    state = SearchState(
        mr_x_pos=14,
        detective_positions=(10, 13, 29),
        mr_x_tickets=(7, 5, 3),
        detective_tickets=((8, 6, 3), (8, 6, 3), (8, 6, 3)),
        turn_idx=0,
        round_num=7,
        max_rounds=20,
    )

    mm = solver.minimax(state, depth=4)
    ab_no_order = solver.alphabeta(state, depth=4, use_move_ordering=False)
    ab_ordered = solver.alphabeta(state, depth=4, use_move_ordering=True)

    assert mm.score == pytest.approx(ab_ordered.score, abs=1e-9)
    assert ab_ordered.pruned_count > 0
    assert ab_ordered.nodes_explored < mm.nodes_explored
    assert ab_ordered.nodes_explored <= ab_no_order.nodes_explored
    assert ab_ordered.elapsed_ms >= 0.0
    assert len(ab_ordered.candidates) == len(get_search_legal_moves(nv_graph, state))


def test_simulated_moves_respect_rules_tickets_and_public_view_boundary() -> None:
    """Search moves are always legal, tickets decrement, and Detective view is isolated."""
    nv_graph = load_default_city_map()
    pf = Pathfinder(nv_graph)
    solver = MinimaxSolver(nv_graph, pf)

    ctrl = GameController(nv_graph)
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.MEDIUM,
        mr_x_start=20,
        detective_starts=(4, 16, 31),
    )
    # Move Mr. X to 26 via METRO, then inspect PublicGameView on Detective 1's turn
    ctrl.apply_move(Move("mr_x", 26, Transport.METRO))
    view = ctrl.get_public_view()
    assert view.revealed_mr_x_position is None

    # Construct Detective SearchState strictly from PublicGameView with a hypothesis (node 20)
    search_state = SearchState.from_public_view(nv_graph, view, hypothesized_mr_x_pos=20)
    assert search_state.mr_x_pos == 20  # Uses hypothesis, NOT secret state.mr_x.position (26)
    assert search_state.turn_idx == 1

    res = solver.alphabeta(search_state, depth=3)
    assert res.best_move is not None
    assert res.best_move in RulesEngine.get_legal_moves(
        nv_graph, state.detectives[0], state.detective_positions
    )

    # Verify simulated move deducts 1 ticket and preserves occupancy restrictions
    next_search = apply_search_move(nv_graph, search_state, res.best_move)
    assert len(set(next_search.detective_positions)) == 3
    t_idx = [Transport.TAXI, Transport.BUS, Transport.METRO].index(res.best_move.transport)
    assert next_search.detective_tickets[0][t_idx] == search_state.detective_tickets[0][t_idx] - 1

    # Verify AIDecisionTrace conversion
    trace = res.to_decision_trace(
        actor_id="detective_1",
        actor_name="Inspector Crimson",
        algorithm_used="Alpha-Beta Minimax (Hypothesis N20)",
        reason_summary="Test trace",
    )
    assert trace.chosen_move == res.best_move
    assert trace.nodes_explored == res.nodes_explored
    assert trace.pruned_count == res.pruned_count
