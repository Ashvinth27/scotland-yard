"""Phase 7 security tests: strict PublicGameView firewall & Detective AI isolation."""

from __future__ import annotations

from src.ai.agents import AIAgentManager
from src.ai.heuristics import choose_heuristic_detective_move
from src.ai.minimax import MinimaxSolver, SearchState
from src.ai.pathfinding import Pathfinder
from src.core.map_loader import load_default_city_map
from src.core.models import Difficulty, GameMode, Move, Transport
from src.engine.game_controller import GameController


def test_public_game_view_hides_mr_x_and_isolates_belief_snapshot() -> None:
    """PublicGameView must not expose Mr. X's secret node or mutable state."""
    graph = load_default_city_map()
    ctrl = GameController(graph)
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.HARD,
        mr_x_start=20,
        detective_starts=(4, 16, 31),
    )

    # Round 1 hidden move
    ctrl.apply_move(Move("mr_x", 26, Transport.METRO))
    view = ctrl.get_public_view()

    assert not hasattr(view, "mr_x")
    assert view.revealed_mr_x_position is None
    assert view.reveal_history == ()
    assert view.mr_x_log == ((1, Transport.METRO),)
    assert view.belief_state is not None
    assert 26 in view.belief_state.get_possible_nodes()

    # Modifying the snapshot returned to PublicGameView must NOT affect GameState.belief_state.
    assert state.belief_state is not None
    view.belief_state.update_on_detective_move(26)
    assert 26 not in view.belief_state.get_possible_nodes()
    assert 26 in state.belief_state.get_possible_nodes()


def test_detective_ai_behavioral_invariance_across_secret_mr_x_positions() -> None:
    """Detective AI produces identical decisions when secret Mr. X locations differ.

    Game A secret path: 10 --TAXI--> 11 --BUS--> 14
    Game B secret path: 28 --TAXI--> 29 --BUS--> 32
    Both games have identical detective positions and identical public transport logs,
    so PublicGameView, BeliefState, heuristic decisions, and Minimax over top belief
    hypotheses must be 100% identical despite Mr. X hiding at Node 14 vs Node 32.
    """
    graph = load_default_city_map()
    pathfinder = Pathfinder(graph)
    solver = MinimaxSolver(graph, pathfinder)

    ctrl_a = GameController(graph)
    state_a = ctrl_a.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.HARD,
        mr_x_start=10,
        detective_starts=(4, 16, 31),
    )

    ctrl_b = GameController(graph)
    state_b = ctrl_b.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.HARD,
        mr_x_start=28,
        detective_starts=(4, 16, 31),
    )

    # Round 1: Both take TAXI to different secret nodes (11 vs 29)
    ctrl_a.apply_move(Move("mr_x", 11, Transport.TAXI))
    ctrl_b.apply_move(Move("mr_x", 29, Transport.TAXI))

    # Detectives make identical moves in Round 1 in both games
    for ctrl in (ctrl_a, ctrl_b):
        ctrl.apply_move(Move("detective_1", 5, Transport.TAXI))
        ctrl.apply_move(Move("detective_2", 17, Transport.TAXI))
        ctrl.apply_move(Move("detective_3", 34, Transport.TAXI))

    # Round 2: Both take BUS to different secret nodes (14 vs 32)
    ctrl_a.apply_move(Move("mr_x", 14, Transport.BUS))
    ctrl_b.apply_move(Move("mr_x", 32, Transport.BUS))

    assert state_a.mr_x.position == 14
    assert state_b.mr_x.position == 32

    view_a = ctrl_a.get_public_view()
    view_b = ctrl_b.get_public_view()
    assert view_a == view_b
    assert view_a.revealed_mr_x_position is None
    assert view_a.belief_state is not None
    assert {14, 32}.issubset(view_a.belief_state.get_possible_nodes())

    # Heuristic Detective AI must make the exact same decision in Game A and Game B
    trace_a = choose_heuristic_detective_move(
        graph, pathfinder, state_a.detectives[0], view_a, view_a.belief_state.probabilities
    )
    trace_b = choose_heuristic_detective_move(
        graph, pathfinder, state_b.detectives[0], view_b, view_b.belief_state.probabilities
    )
    assert trace_a.chosen_move == trace_b.chosen_move
    assert trace_a.candidates == trace_b.candidates

    # Minimax over belief hypothesis constructed strictly from PublicGameView must also match
    top_hyp_a = view_a.belief_state.get_highest_probability_node()
    top_hyp_b = view_b.belief_state.get_highest_probability_node()  # type: ignore[union-attr]
    assert top_hyp_a == top_hyp_b

    ss_a = SearchState.from_public_view(graph, view_a, hypothesized_mr_x_pos=top_hyp_a)
    ss_b = SearchState.from_public_view(graph, view_b, hypothesized_mr_x_pos=top_hyp_b)
    res_a = solver.alphabeta(ss_a, depth=3)
    res_b = solver.alphabeta(ss_b, depth=3)
    assert res_a.best_move == res_b.best_move
    assert res_a.score == res_b.score


def test_agent_manager_all_difficulties_invariant_to_secret_mr_x() -> None:
    """Easy, Medium, and Hard Detective AI produce identical outputs regardless of secret pos."""
    graph = load_default_city_map()
    manager = AIAgentManager(graph)

    ctrl_a = GameController(graph)
    state_a = ctrl_a.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.HARD,
        mr_x_start=10,
        detective_starts=(4, 16, 31),
    )
    ctrl_b = GameController(graph)
    state_b = ctrl_b.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.HARD,
        mr_x_start=28,
        detective_starts=(4, 16, 31),
    )

    # Identical public logs (TAXI then BUS) while secret positions diverge (14 vs 32)
    ctrl_a.apply_move(Move("mr_x", 11, Transport.TAXI))
    ctrl_b.apply_move(Move("mr_x", 29, Transport.TAXI))
    for ctrl in (ctrl_a, ctrl_b):
        ctrl.apply_move(Move("detective_1", 5, Transport.TAXI))
        ctrl.apply_move(Move("detective_2", 17, Transport.TAXI))
        ctrl.apply_move(Move("detective_3", 34, Transport.TAXI))
    ctrl_a.apply_move(Move("mr_x", 14, Transport.BUS))
    ctrl_b.apply_move(Move("mr_x", 32, Transport.BUS))

    view_a = ctrl_a.get_public_view()
    view_b = ctrl_b.get_public_view()
    assert view_a == view_b

    for difficulty in (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD):
        for det_idx in range(3):
            trace_a = manager.choose_detective_move(
                state_a.detectives[det_idx], view_a, difficulty
            )
            trace_b = manager.choose_detective_move(
                state_b.detectives[det_idx], view_b, difficulty
            )
            assert trace_a.chosen_move == trace_b.chosen_move
            assert trace_a.candidates == trace_b.candidates
            assert trace_a.nodes_explored == trace_b.nodes_explored
            assert trace_a.reason_summary == trace_b.reason_summary


def test_mode_a_public_view_redacts_mr_x_ai_decision_trace() -> None:
    """In Mode A, PublicGameView must never expose AI Mr. X's decision trace mid-game."""
    ctrl = GameController()
    ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.HARD,
        mr_x_start=20,
        detective_starts=(4, 16, 31),
    )

    outcome, internal_trace = ctrl.step_ai_turn()
    assert internal_trace.actor_id == "mr_x"
    assert outcome.is_game_over is False

    view = ctrl.get_public_view()
    assert view.revealed_mr_x_position is None
    assert view.last_ai_trace is None  # Strictly redacted during active play!
