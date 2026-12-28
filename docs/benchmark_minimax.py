"""Benchmark comparing Minimax vs. Alpha-Beta Pruning on New Veridian scenarios.

Run directly from the project root:
    .venv/bin/python docs/benchmark_minimax.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.ai.belief_state import BeliefState  # noqa: E402
from src.ai.minimax import MinimaxSolver, SearchState  # noqa: E402
from src.ai.pathfinding import Pathfinder  # noqa: E402
from src.core.map_loader import load_default_city_map  # noqa: E402
from src.core.models import Difficulty, GameMode, Move, Transport  # noqa: E402
from src.engine.game_controller import GameController  # noqa: E402


def build_benchmark_scenarios() -> list[tuple[str, SearchState]]:
    """Create representative early, mid-game, and endgame SearchStates."""
    mr_x_tickets = (10, 7, 5)
    det_tickets = ((10, 8, 4), (10, 8, 4), (10, 8, 4))

    return [
        (
            "Early Game (Mr. X Turn, Open Map)",
            SearchState(
                mr_x_pos=20,
                detective_positions=(4, 16, 31),
                mr_x_tickets=mr_x_tickets,
                detective_tickets=det_tickets,
                turn_idx=0,
                round_num=1,
                max_rounds=20,
            ),
        ),
        (
            "Mid-Game Pursuit (Detective 1 Turn)",
            SearchState(
                mr_x_pos=14,
                detective_positions=(10, 13, 29),
                mr_x_tickets=(7, 5, 3),
                detective_tickets=((8, 6, 3), (8, 6, 3), (8, 6, 3)),
                turn_idx=1,
                round_num=7,
                max_rounds=20,
            ),
        ),
        (
            "Tight Endgame (Mr. X Pressured at Node 8)",
            SearchState(
                mr_x_pos=8,
                detective_positions=(5, 7, 16),
                mr_x_tickets=(4, 2, 1),
                detective_tickets=((5, 4, 2), (5, 4, 2), (5, 4, 2)),
                turn_idx=0,
                round_num=15,
                max_rounds=20,
            ),
        ),
    ]


def run_benchmarks() -> None:
    """Execute Minimax vs. Alpha-Beta comparisons across depths and print summary."""
    graph = load_default_city_map()
    pathfinder = Pathfinder(graph)
    solver = MinimaxSolver(graph, pathfinder)

    print("Scotland Yard: Minimax vs. Alpha-Beta Pruning Benchmark")
    print("=" * 86)

    for title, state in build_benchmark_scenarios():
        print(f"\nScenario: {title}")
        print(
            f"{'Depth':<6} {'Algorithm':<26} {'Score':>9} {'Nodes':>9} "
            f"{'Pruned':>8} {'Saved %':>8} {'Time (ms)':>10}"
        )
        print("-" * 86)

        for depth in (2, 3, 4):
            mm = solver.minimax(state, depth=depth)
            ab_no_order = solver.alphabeta(state, depth=depth, use_move_ordering=False)
            ab_ordered = solver.alphabeta(state, depth=depth, use_move_ordering=True)

            assert abs(mm.score - ab_no_order.score) < 1e-9
            assert abs(mm.score - ab_ordered.score) < 1e-9

            for label, res in (
                ("Minimax (Unpruned)", mm),
                ("Alpha-Beta (No Ordering)", ab_no_order),
                ("Alpha-Beta (Move Ordered)", ab_ordered),
            ):
                saved_pct = (
                    (1.0 - res.nodes_explored / mm.nodes_explored) * 100.0
                    if mm.nodes_explored > 0
                    else 0.0
                )
                print(
                    f"{depth:<6} {label:<26} {res.score:>9.2f} {res.nodes_explored:>9d} "
                    f"{res.pruned_count:>8d} {saved_pct:>7.1f}% {res.elapsed_ms:>10.3f}"
                )

        # Also measure Depth 5 Alpha-Beta (Move Ordered) target responsiveness
        ab_d5 = solver.alphabeta(state, depth=5, use_move_ordering=True)
        print(
            f"{5:<6} {'Alpha-Beta (Move Ordered)':<26} {ab_d5.score:>9.2f} "
            f"{ab_d5.nodes_explored:>9d} {ab_d5.pruned_count:>8d} {'-':>8} {ab_d5.elapsed_ms:>10.3f}"
        )


def run_bfs_and_agent_benchmarks() -> None:
    """Measure BFS timing and Easy/Medium/Hard end-to-end AI turn latency."""
    graph = load_default_city_map()

    # 1. BFS All-Pairs Table & Pathfinding Timing (averaged over 100 runs)
    t0 = time.perf_counter()
    for _ in range(100):
        pf = Pathfinder(graph)
    precompute_ms = ((time.perf_counter() - t0) * 1000.0) / 100.0

    n = graph.node_count()
    pf = Pathfinder(graph)
    t1 = time.perf_counter()
    for _ in range(1000):
        pf.bfs_shortest_path(1, n)
    unconstrained_bfs_ms = ((time.perf_counter() - t1) * 1000.0) / 1000.0

    tickets = {Transport.TAXI: 6, Transport.BUS: 4, Transport.METRO: 2}
    t2 = time.perf_counter()
    for _ in range(200):
        pf.bfs_shortest_path(1, n, tickets=tickets)
    ticket_bfs_ms = ((time.perf_counter() - t2) * 1000.0) / 200.0

    print("\nBFS Pathfinding Performance")
    print("=" * 86)
    print(f"All-pairs distance matrix precomputation ({n}x{n}): {precompute_ms:.4f} ms")
    print(f"Single unconstrained BFS shortest path (1 -> {n}): {unconstrained_bfs_ms:.4f} ms")
    print(f"Single ticket-aware BFS shortest path (1 -> {n}): {ticket_bfs_ms:.4f} ms")

    # 2. End-to-End AI Agent Latency by Mode & Difficulty
    print("\nEnd-to-End AI Agent Response Latency")
    print("=" * 86)
    print(
        f"{'Role':<18} {'Difficulty':<10} {'Depth':>5} {'Nodes':>8} "
        f"{'Pruned':>8} {'Wall Time (ms)':>15}"
    )
    print("-" * 86)

    for diff in (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD):
        ctrl_x = GameController(graph)
        state_x = ctrl_x.start_new_game(
            mode=GameMode.HUMAN_DETECTIVES,
            difficulty=diff,
            mr_x_start=14,
            detective_starts=(10, 13, 29),
        )
        t_start = time.perf_counter()
        trace_x = ctrl_x.ai_manager.choose_mr_x_move(state_x)
        wall_x = (time.perf_counter() - t_start) * 1000.0
        print(
            f"{'Mr. X':<18} {diff.value:<10} {trace_x.search_depth:>5d} "
            f"{trace_x.nodes_explored:>8d} {trace_x.pruned_count:>8d} {wall_x:>15.3f}"
        )

    # Detective AI with 3 active belief hypotheses (after hidden METRO move)
    for diff in (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD):
        ctrl_d = GameController(graph)
        state_d = ctrl_d.start_new_game(
            mode=GameMode.HUMAN_MR_X,
            difficulty=diff,
            mr_x_start=20,
            detective_starts=(4, 16, 31),
        )
        ctrl_d.apply_move(Move("mr_x", 26, Transport.METRO))
        # Set 3-hypothesis belief distribution representative of mid-game ambiguity
        state_d.belief_state = BeliefState({2: 0.34, 20: 0.33, 26: 0.33})
        view = ctrl_d.get_public_view()

        t_start = time.perf_counter()
        trace_d = ctrl_d.ai_manager.choose_detective_move(
            state_d.detectives[0], view, diff
        )
        wall_d = (time.perf_counter() - t_start) * 1000.0
        print(
            f"{'Detective (3-Hyp)':<18} {diff.value:<10} {trace_d.search_depth:>5d} "
            f"{trace_d.nodes_explored:>8d} {trace_d.pruned_count:>8d} {wall_d:>15.3f}"
        )


if __name__ == "__main__":
    run_benchmarks()
    run_bfs_and_agent_benchmarks()
