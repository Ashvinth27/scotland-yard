"""Phase 7 tests: Bayesian belief-state propagation, invariants, and edge cases."""

from __future__ import annotations

import random

import pytest

from src.ai.belief_state import BeliefInvariantError, BeliefState
from src.core.graph import CityGraph
from src.core.map_loader import load_default_city_map
from src.core.models import Difficulty, GameMode, Move, NodeInfo, Role, Transport
from src.engine.game_controller import GameController


def _make_five_node_belief_graph() -> CityGraph:
    """Small deterministic graph for exact hand-calculated probability tests.

    Edges:
        1 --TAXI-- 2 --TAXI-- 3 --BUS-- 5
                   |                    ^
                 TAXI                   |
                   |                   BUS
                   4 -------------------+
    """
    g = CityGraph("BeliefMini")
    for nid in range(1, 6):
        g.add_node(NodeInfo(nid, f"N{nid}", "Test", nid * 40, 100))
    g.add_edge(1, 2, Transport.TAXI)
    g.add_edge(2, 3, Transport.TAXI)
    g.add_edge(2, 4, Transport.TAXI)
    g.add_edge(3, 5, Transport.BUS)
    g.add_edge(4, 5, Transport.BUS)
    return g


def test_belief_initialization_excludes_detectives_and_sums_to_one() -> None:
    """Initial belief must be uniform across all 57 non-detective nodes."""
    graph = load_default_city_map()
    det_positions = {4, 16, 31}
    belief = BeliefState.initialize(graph, det_positions)

    assert len(belief.get_possible_nodes()) == 57
    for det_node in det_positions:
        assert det_node not in belief.get_possible_nodes()
        assert belief.probability_at(det_node) == 0.0

    expected = 1.0 / 57.0
    for node_id in belief.get_possible_nodes():
        assert belief.probability_at(node_id) == pytest.approx(expected, abs=1e-12)

    assert sum(belief.probabilities.values()) == pytest.approx(1.0, abs=1e-12)


def test_exact_numerical_propagation_elimination_and_inconsistent_prior_pruning() -> None:
    """Verify hand-calculated transition, non-capture elimination, and pruning."""
    g = _make_five_node_belief_graph()
    # Detective starts at node 5 -> prior is uniform 0.25 over {1, 2, 3, 4}.
    belief = BeliefState.initialize(g, {5})
    assert belief.probability_at(1) == pytest.approx(0.25)

    # 1) Mr. X takes TAXI (detective still at 5):
    #    1 -> [2] (0.25), 2 -> [1,3,4] (0.25/3 each), 3 -> [2] (0.25), 4 -> [2] (0.25)
    belief.update_on_mr_x_move(g, Transport.TAXI, {5})
    assert belief.probability_at(2) == pytest.approx(0.75)
    assert belief.probability_at(1) == pytest.approx(1.0 / 12.0)
    assert belief.probability_at(3) == pytest.approx(1.0 / 12.0)
    assert belief.probability_at(4) == pytest.approx(1.0 / 12.0)
    assert sum(belief.probabilities.values()) == pytest.approx(1.0, abs=1e-12)
    assert belief.get_highest_probability_node() == 2

    # 2) Detective moves from 5 -> 3 without capture: node 3 eliminated, Z = 11/12.
    belief.update_on_detective_move(3)
    assert belief.probability_at(3) == 0.0
    assert belief.probability_at(2) == pytest.approx(9.0 / 11.0)
    assert belief.probability_at(1) == pytest.approx(1.0 / 11.0)
    assert belief.probability_at(4) == pytest.approx(1.0 / 11.0)
    assert sum(belief.probabilities.values()) == pytest.approx(1.0, abs=1e-12)

    # 3) Mr. X takes BUS (with detective at 3):
    #    Nodes 1 and 2 have no BUS edges (inconsistent -> pruned); only 4 -> [5] is valid!
    belief.update_on_mr_x_move(g, Transport.BUS, {3})
    assert belief.get_possible_nodes() == {5}
    assert belief.probability_at(5) == pytest.approx(1.0)


def test_zero_normalization_raises_belief_invariant_error() -> None:
    """Any update yielding Z = 0 must raise BeliefInvariantError loudly."""
    g = _make_five_node_belief_graph()

    # Case A: Observing METRO when no node has a METRO edge -> Z = 0
    belief = BeliefState.initialize(g, {5})
    with pytest.raises(BeliefInvariantError, match="Z=0"):
        belief.update_on_mr_x_move(g, Transport.METRO, {5})

    # Case B: All legal TAXI destinations from singleton node {1} are blocked by detective at 2
    singleton = BeliefState({1: 1.0})
    with pytest.raises(BeliefInvariantError, match="Z=0"):
        singleton.update_on_mr_x_move(g, Transport.TAXI, {2})

    # Case C: Eliminating the sole remaining node on non-capture detective move -> Z = 0
    with pytest.raises(BeliefInvariantError, match="Z=0"):
        singleton.update_on_detective_move(1)

    # Case D: All nodes occupied at initialization
    with pytest.raises(BeliefInvariantError, match="all city nodes are occupied"):
        BeliefState.initialize(g, {1, 2, 3, 4, 5})


def test_reveal_collapse_and_repeated_observations() -> None:
    """Reveal collapses belief to 1 node; repeated transport clues narrow possibilities."""
    nv_graph = load_default_city_map()
    ctrl = GameController(nv_graph)
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.MEDIUM,
        mr_x_start=2,
        detective_starts=(4, 16, 31),
    )

    assert state.belief_state is not None
    assert len(state.belief_state.get_possible_nodes()) == 57

    # Round 1: Mr. X takes METRO from 2 -> 11 (only 8 Metro nodes exist in city)
    ctrl.apply_move(Move("mr_x", 11, Transport.METRO))
    possible_after_metro = state.belief_state.get_possible_nodes()
    assert 11 in possible_after_metro
    assert len(possible_after_metro) < 10  # Only Metro stations not occupied by D2(16)!
    assert 16 not in possible_after_metro
    assert sum(state.belief_state.probabilities.values()) == pytest.approx(1.0)

    # Finish Round 1 & Round 2, then Round 3 reveal at Node 29
    for _ in range(3):
        m = next(mv for mv in ctrl.get_legal_moves_for_current_player() if mv.destination != state.mr_x.position)
        ctrl.apply_move(m)
    ctrl.apply_move(Move("mr_x", 2, Transport.METRO))  # R2
    for _ in range(3):
        m = next(mv for mv in ctrl.get_legal_moves_for_current_player() if mv.destination != state.mr_x.position)
        ctrl.apply_move(m)
    ctrl.apply_move(Move("mr_x", 11, Transport.METRO))  # R3 (Reveal)

    assert state.belief_state.get_possible_nodes() == {11}
    assert state.belief_state.probability_at(11) == pytest.approx(1.0)
    assert state.belief_state.get_highest_probability_node() == 11


def test_true_mr_x_position_never_lost_across_full_valid_games() -> None:
    """Across multi-round games, sum(P)==1 and true Mr. X is always in belief set."""
    nv_graph = load_default_city_map()
    rng = random.Random(12345)

    for seed_idx in range(3):
        ctrl = GameController(nv_graph)
        state = ctrl.start_new_game(
            mode=GameMode.HUMAN_MR_X,
            difficulty=Difficulty.HARD,
            rng_seed=100 + seed_idx,
        )
        assert state.belief_state is not None
        assert state.mr_x.position in state.belief_state.get_possible_nodes()

        while not state.is_game_over:
            moves = ctrl.get_legal_moves_for_current_player()
            player = ctrl.get_current_player()
            if player.role == Role.DETECTIVE:
                # Prefer non-capturing moves sometimes so games run deep into rounds
                non_cap = [m for m in moves if m.destination != state.mr_x.position]
                chosen = rng.choice(non_cap) if (non_cap and rng.random() < 0.8) else rng.choice(moves)
            else:
                chosen = rng.choice(moves)

            ctrl.apply_move(chosen)
            assert state.belief_state is not None
            assert sum(state.belief_state.probabilities.values()) == pytest.approx(1.0, abs=1e-9)
            assert state.mr_x.position in state.belief_state.get_possible_nodes()
