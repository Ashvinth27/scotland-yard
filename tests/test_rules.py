"""Phase 3 tests: movement rules, tickets, collisions, skips, reveals, and win states."""

from __future__ import annotations

import random

import pytest

from src.core.graph import CityGraph
from src.core.models import Difficulty, GameMode, Move, NodeInfo, Role, Transport
from src.engine.game_controller import GameController, IllegalMoveError


def _make_line_and_hub_graph() -> CityGraph:
    """Create a small deterministic graph for isolated rule and edge-case tests.

    Topology:
        1 --(TAXI, BUS)-- 2 --(TAXI)-- 3 --(TAXI)-- 4
                          |
                       (METRO)
                          |
                          5 --(TAXI)-- 6
    """
    g = CityGraph("MiniCity")
    for nid, name in [
        (1, "N1"),
        (2, "N2"),
        (3, "N3"),
        (4, "N4"),
        (5, "N5"),
        (6, "N6"),
    ]:
        g.add_node(NodeInfo(nid, name, "Test", nid * 50, 100))

    g.add_edge(1, 2, Transport.TAXI)
    g.add_edge(1, 2, Transport.BUS)
    g.add_edge(2, 3, Transport.TAXI)
    g.add_edge(3, 4, Transport.TAXI)
    g.add_edge(2, 5, Transport.METRO)
    g.add_edge(5, 6, Transport.TAXI)
    return g


def test_turn_order_and_permanent_ticket_consumption() -> None:
    """Verify exact Mr. X -> D1 -> D2 -> D3 cycle and permanent ticket deduction."""
    ctrl = GameController()
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.EASY,
        mr_x_start=20,
        detective_starts=(4, 16, 31),
    )

    assert state.round_num == 1
    assert state.current_player.id == "mr_x"
    initial_x_taxi = state.mr_x.tickets[Transport.TAXI]

    # Mr. X moves 20 -> 19 via TAXI (away from detectives at 4, 16, 31)
    x_move = Move("mr_x", 19, Transport.TAXI)
    ctrl.apply_move(x_move)
    assert state.mr_x.tickets[Transport.TAXI] == initial_x_taxi - 1
    assert state.current_player.id == "detective_1"

    # D1, D2, D3 each take 1 move
    for expected_id in ("detective_1", "detective_2", "detective_3"):
        det = state.current_player
        assert det.id == expected_id
        legal = ctrl.get_legal_moves_for_current_player()
        move = next(m for m in legal if m.destination != state.mr_x.position)
        before = det.tickets[move.transport]
        ctrl.apply_move(move)
        assert det.tickets[move.transport] == before - 1

    # Round 2 begins back at Mr. X, and tickets did NOT replenish.
    assert state.round_num == 2
    assert state.current_player.id == "mr_x"
    assert state.mr_x.tickets[Transport.TAXI] == initial_x_taxi - 1


def test_invalid_moves_and_ticket_exhaustion_rejected() -> None:
    """Controller must reject wrong player, missing edges, and exhausted tickets."""
    ctrl = GameController(graph=_make_line_and_hub_graph())
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=1,
        detective_starts=(4, 5, 6),
        mr_x_tickets={Transport.TAXI: 1, Transport.BUS: 0, Transport.METRO: 0},
    )

    # Wrong player ID
    with pytest.raises(IllegalMoveError, match="belongs to player"):
        ctrl.apply_move(Move("detective_1", 2, Transport.TAXI))

    # Non-existent edge
    with pytest.raises(IllegalMoveError, match="No TAXI connection"):
        ctrl.apply_move(Move("mr_x", 3, Transport.TAXI))

    # Exhausted BUS ticket (edge 1->2 BUS exists, but tickets[BUS] == 0)
    with pytest.raises(IllegalMoveError, match="0 remaining BUS tickets"):
        ctrl.apply_move(Move("mr_x", 2, Transport.BUS))

    # Valid TAXI move consumes Mr. X's only TAXI ticket permanently
    ctrl.apply_move(Move("mr_x", 2, Transport.TAXI))
    assert state.mr_x.tickets[Transport.TAXI] == 0


def test_detective_collision_and_mr_x_no_self_capture() -> None:
    """Detectives cannot share nodes, and Mr. X cannot move onto a detective."""
    ctrl = GameController(graph=_make_line_and_hub_graph())
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.EASY,
        mr_x_start=6,
        detective_starts=(1, 2, 3),
    )

    # Mr. X is at 6, connected only to 5. Legal move exists (6 -> 5).
    # Put D1=2, D2=3, D3=4 by moving Mr. X to 5? Wait: D3 is at 3, D2 is at 2, D1 is at 1.
    # Let's test Mr. X cannot move onto D3 if adjacent:
    ctrl2 = GameController(graph=_make_line_and_hub_graph())
    ctrl2.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=2,
        detective_starts=(1, 3, 5),
    )
    # From node 2, neighbors are 1 (D1), 3 (D2), 5 (D3) -> ALL occupied by detectives!
    # Wait: Mr. X has 0 legal moves at Round 1 start -> Detectives win immediately!
    assert ctrl2.state is not None
    assert ctrl2.state.is_game_over is True
    assert ctrl2.state.winner == Role.DETECTIVE

    # Now test partial adjacency: Mr. X at 2, D1 at 1, D2 at 4, D3 at 6.
    ctrl3 = GameController(graph=_make_line_and_hub_graph())
    ctrl3.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=2,
        detective_starts=(1, 4, 6),
    )
    x_dests = {m.destination for m in ctrl3.get_legal_moves_for_current_player()}
    assert 1 not in x_dests  # Occupied by D1
    assert {3, 5}.issubset(x_dests)

    with pytest.raises(IllegalMoveError, match="detective node"):
        ctrl3.apply_move(Move("mr_x", 1, Transport.TAXI))

    # Mr. X moves 2 -> 5 via METRO. Now it's D1's turn at node 1.
    ctrl3.apply_move(Move("mr_x", 5, Transport.METRO))
    assert ctrl3.get_current_player().id == "detective_1"

    # Put D1 at node 3 and D2 at node 4: D1 cannot move to node 4 (occupied by D2).
    state3 = ctrl3.state
    assert state3 is not None
    state3.detectives[0].position = 3
    d1_dests = {m.destination for m in ctrl3.get_legal_moves_for_current_player()}
    assert 4 not in d1_dests
    with pytest.raises(IllegalMoveError, match="already occupied by a detective"):
        ctrl3.apply_move(Move("detective_1", 4, Transport.TAXI))


def test_immediate_capture_ends_game() -> None:
    """Entering Mr. X's node immediately captures Mr. X and ends the game."""
    ctrl = GameController(graph=_make_line_and_hub_graph())
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.EASY,
        mr_x_start=3,
        detective_starts=(1, 5, 6),
    )
    # Mr. X moves 3 -> 2 via TAXI
    ctrl.apply_move(Move("mr_x", 2, Transport.TAXI))
    # D1 at 1 moves 1 -> 2 via TAXI -> immediate capture!
    outcome = ctrl.apply_move(Move("detective_1", 2, Transport.TAXI))

    assert outcome.is_game_over is True
    assert outcome.winner == Role.DETECTIVE
    assert state.is_game_over is True
    assert state.winner == Role.DETECTIVE

    with pytest.raises(IllegalMoveError, match="already over"):
        ctrl.apply_move(Move("detective_2", 2, Transport.METRO))


def test_skipped_detective_turn_when_stuck() -> None:
    """A detective with zero legal moves is automatically skipped."""
    ctrl = GameController(graph=_make_line_and_hub_graph())
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.EASY,
        mr_x_start=6,
        detective_starts=(1, 3, 4),
        detective_tickets={Transport.TAXI: 2, Transport.BUS: 0, Transport.METRO: 0},
    )
    # Exhaust D1's tickets manually so D1 has 0 legal moves, while D2 and D3 can move.
    state.detectives[0].tickets[Transport.TAXI] = 0

    outcome = ctrl.apply_move(Move("mr_x", 5, Transport.TAXI))
    assert "detective_1" in outcome.skipped_detectives
    assert state.current_player.id == "detective_2"
    assert any("turn skipped" in msg for msg in state.event_log)


def test_all_detectives_stuck_ends_in_mr_x_win() -> None:
    """If all 3 detectives have no legal moves simultaneously, Mr. X wins immediately."""
    ctrl = GameController(graph=_make_line_and_hub_graph())
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=6,
        detective_starts=(1, 3, 4),
        detective_tickets={Transport.TAXI: 0, Transport.BUS: 0, Transport.METRO: 0},
    )

    outcome = ctrl.apply_move(Move("mr_x", 5, Transport.TAXI))
    assert outcome.is_game_over is True
    assert outcome.winner == Role.MR_X
    assert "All detectives have no legal moves" in outcome.reason


def test_reveal_rounds_visibility_and_public_view_boundary() -> None:
    """PublicGameView hides Mr. X except immediately after reveal-round moves."""
    ctrl = GameController()
    ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.MEDIUM,
        mr_x_start=20,
        detective_starts=(4, 16, 31),
    )

    for round_num in range(1, 5):
        # Before Mr. X moves in Round 3, Round 3 position is not yet revealed.
        assert ctrl.get_public_view().revealed_mr_x_position is None

        x_move = ctrl.get_legal_moves_for_current_player()[0]
        outcome = ctrl.apply_move(x_move)
        view = ctrl.get_public_view()

        if round_num == 3:
            assert outcome.revealed_position == x_move.destination
            assert view.revealed_mr_x_position == x_move.destination
            assert view.reveal_history == ((3, x_move.destination),)
        else:
            assert outcome.revealed_position is None
            assert view.revealed_mr_x_position is None

        # Finish detective turns cleanly without capturing Mr. X
        for _ in range(3):
            det_moves = ctrl.get_legal_moves_for_current_player()
            safe_move = next(
                m for m in det_moves if m.destination != ctrl.state.mr_x.position
            )
            ctrl.apply_move(safe_move)


def test_twenty_round_escape_and_round_20_capture_edge_cases() -> None:
    """Test both Round 20 survival win for Mr. X and Round 20 capture win for Detectives."""
    # Case A: Mr. X survives all 20 rounds -> Mr. X wins.
    ctrl = GameController()
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.HARD,
        mr_x_start=26,
        detective_starts=(4, 12, 16),
    )

    while not state.is_game_over:
        player = ctrl.get_current_player()
        moves = ctrl.get_legal_moves_for_current_player()
        if player.role == Role.DETECTIVE:
            # Keep detectives moving across north Bus/Taxi hubs (nodes 5..18) without
            # capturing Mr. X, using BUS/METRO before TAXI so they stay mobile all 20 rounds.
            non_capturing = [m for m in moves if m.destination != state.mr_x.position]
            north_moves = [m for m in non_capturing if m.destination <= 18]
            pool = north_moves if north_moves else non_capturing
            chosen = max(
                pool,
                key=lambda m: (
                    1 if m.transport == Transport.BUS else (0 if m.transport == Transport.METRO else -1),
                    m.destination,
                ),
            )
        else:
            # Mr. X stays in University Quarter (nodes 19..27) and uses BUS/METRO/TAXI
            # across connected hubs (e.g. 20 <-> 26 via METRO, 22 <-> 24 <-> 26 via BUS/TAXI)
            # so Mr. X does not exhaust TAXI tickets early.
            south_moves = [m for m in moves if 19 <= m.destination <= 27]
            # Prefer METRO/BUS first so TAXI tickets are conserved for later rounds.
            chosen = max(
                south_moves,
                key=lambda m: (
                    1 if m.transport == Transport.METRO else (0 if m.transport == Transport.BUS else -1)
                ),
            )
        ctrl.apply_move(chosen)

    assert state.round_num == 20
    assert state.winner == Role.MR_X
    assert len(state.reveal_history) == 5
    assert [r for r, _ in state.reveal_history] == [3, 7, 11, 15, 19]

    # Case B: Capture during Round 20 (before Round 20 ends) -> Detectives win!
    ctrl_cap = GameController(graph=_make_line_and_hub_graph())
    cap_state = ctrl_cap.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.HARD,
        mr_x_start=3,
        detective_starts=(1, 5, 6),
    )
    cap_state.round_num = 20
    ctrl_cap.apply_move(Move("mr_x", 2, Transport.TAXI))
    outcome = ctrl_cap.apply_move(Move("detective_1", 2, Transport.TAXI))

    assert outcome.is_game_over is True
    assert outcome.winner == Role.DETECTIVE
    assert cap_state.round_num == 20


def test_mr_x_trapped_by_ticket_exhaustion_loses() -> None:
    """If Mr. X runs out of usable tickets at the start of a round, Detectives win."""
    ctrl = GameController(graph=_make_line_and_hub_graph())
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=5,
        detective_starts=(1, 3, 4),
        mr_x_tickets={Transport.TAXI: 1, Transport.BUS: 0, Transport.METRO: 0},
    )
    # Node 6 only has a TAXI edge back to 5. Mr. X spends their last TAXI ticket to reach 6.
    ctrl.apply_move(Move("mr_x", 6, Transport.TAXI))
    assert state.mr_x.tickets[Transport.TAXI] == 0

    # Detectives finish Round 1 (some may be skipped due to blocking on the tiny graph).
    while not state.is_game_over and state.current_player.role == Role.DETECTIVE:
        det_moves = ctrl.get_legal_moves_for_current_player()
        ctrl.apply_move(det_moves[0])

    # Entering Round 2, Mr. X at node 6 has 0 TAXI tickets and no other connections -> trapped!
    assert state.is_game_over is True
    assert state.winner == Role.DETECTIVE
    assert "no legal moves" in state.game_over_reason



def test_human_detectives_may_move_in_any_order_but_once_each() -> None:
    for seed in range(12):
        rng, controller = random.Random(seed), GameController()
        controller.start_new_game(GameMode.HUMAN_DETECTIVES, Difficulty.EASY, rng_seed=seed)
        state, movers, round_num = controller.state, [], 1
        while not state.is_game_over:
            if state.round_num != round_num:
                movers, round_num = [], state.round_num
            if not state.current_player.is_human:
                assert controller.get_switchable_detectives() == []
                controller.step_ai_turn()
                continue
            others = controller.get_switchable_detectives()
            if others and rng.random() < 0.6:
                controller.select_detective(rng.choice(others))
            mover = state.current_player.id
            assert mover not in movers
            movers.append(mover)
            for done in movers:
                with pytest.raises(ValueError):
                    controller.select_detective(done)
            controller.apply_move(rng.choice(controller.get_legal_moves_for_current_player()))
        assert len(state.mr_x_log) <= state.round_num <= 20
