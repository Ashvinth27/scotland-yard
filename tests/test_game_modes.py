"""Phase 4 tests: complete Mode A & Mode B scripted human-controlled sessions."""

from __future__ import annotations

import pytest

from main import CLIGameSession
from src import config
from src.ai.belief_state import BeliefState
from src.ai.pathfinding import Pathfinder
from src.core.models import Difficulty, GameMode, Move, Role, Transport
from src.core.rules import RulesEngine
from src.engine.game_controller import GameController


def _make_scripted_input(responses: list[str]):
    """Return an input_fn yielding predetermined answers in order."""
    iterator = iter(responses)

    def _input(prompt: str) -> str:
        try:
            return next(iterator)
        except StopIteration as exc:
            raise AssertionError(f"Script ran out of inputs at prompt: {prompt!r}") from exc

    return _input


def test_mode_a_complete_scripted_game_capture_and_no_hidden_leak() -> None:
    """Mode A: Human controls 3 detectives, captures Mr. X, and never sees hidden pos."""
    outputs: list[str] = []

    # Script Mr. X's placeholder moves deterministically so we know where Mr. X is hidden:
    # R1: 25 -> 22 (hidden), R2: 22 -> 19 (hidden), R3: 19 -> 20 (REVEALED at 20!), R4: 20 -> 21 (hidden)
    mr_x_script = iter(
        [
            Move("mr_x", 22, Transport.TAXI),
            Move("mr_x", 19, Transport.TAXI),
            Move("mr_x", 20, Transport.TAXI),
            Move("mr_x", 21, Transport.TAXI),
        ]
    )

    # Human detective moves:
    # R1: D1(4->7), D2(16->9), D3(31->28)
    # R2: D1(7->19? Wait: R2 Mr.X is at 19! Let D1 stay at 7->8 so capture waits until after R3 reveal!)
    # R2: D1(7->8), D2(9->6), D3(28->29)
    # R3: D1(8->20 via METRO -> CAPTURES Mr. X at revealed node 20!)
    scripted_inputs = [
        # Round 1
        "7 TAXI",
        "9 TAXI",
        "28 TAXI",
        # Round 2
        "8 TAXI",
        "6 TAXI",
        "29 TAXI",
        # Round 3: D1 uses METRO from 8 to 20 and captures Mr. X immediately!
        "20 METRO",
        # Game over -> do not restart
        "n",
    ]

    ctrl = GameController()
    session = CLIGameSession(
        controller=ctrl,
        input_fn=_make_scripted_input(scripted_inputs),
        output_fn=outputs.append,
        opponent_move_fn=lambda _c: next(mr_x_script),
    )

    session.run(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.MEDIUM,
        mr_x_start=25,
        detective_starts=(4, 16, 31),
    )

    full_text = "\n".join(outputs)

    # Hidden positions 22 (Round 1) and 19 (Round 2) must NEVER appear in Mode A output.
    assert "Node 22" not in full_text
    assert "REVEALED at Node 22" not in full_text
    assert "REVEALED at Node 19" not in full_text

    # Round 3 reveal at Node 20 MUST appear, followed by Detective capture victory.
    assert "REVEALED at Node 20" in full_text
    assert "Winner: DETECTIVE" in full_text
    assert ctrl.state is not None
    assert ctrl.state.is_game_over is True
    assert ctrl.state.winner == Role.DETECTIVE


def test_mode_b_complete_scripted_game_mr_x_escape() -> None:
    """Mode B: Human controls Mr. X across all 20 rounds and wins by escape."""
    outputs: list[str] = []

    # Human Mr. X stays in University Quarter (26 <-> 20 via METRO/TAXI, 20 <-> 22 <-> 24 <-> 26 via BUS/TAXI)
    # Using METRO (5), BUS (7), TAXI (8) = 20 moves safely within Mr. X's 22-ticket budget.
    human_moves = [
        "20 METRO",  # R1
        "26 METRO",  # R2
        "20 METRO",  # R3 (Reveal)
        "26 METRO",  # R4
        "20 METRO",  # R5 (all 5 METRO used)
        "22 BUS",    # R6
        "24 BUS",    # R7 (Reveal)
        "26 BUS",    # R8
        "24 BUS",    # R9
        "22 BUS",    # R10
        "20 BUS",    # R11 (Reveal)
        "22 BUS",    # R12 (all 7 BUS used)
        "25 TAXI",   # R13
        "26 TAXI",   # R14
        "25 TAXI",   # R15 (Reveal)
        "22 TAXI",   # R16
        "25 TAXI",   # R17
        "26 TAXI",   # R18
        "25 TAXI",   # R19 (Reveal)
        "26 TAXI",   # R20 -> survive Round 20 -> Mr. X wins!
        "n",         # Do not restart
    ]

    def _safe_north_detective(controller: GameController) -> Move:
        """Keep placeholder detectives patrolling northern nodes (<=18) for the 20-round test."""
        moves = controller.get_legal_moves_for_current_player()
        north = [m for m in moves if m.destination <= 18]
        pool = north if north else moves
        return max(
            pool,
            key=lambda m: (
                1 if m.transport == Transport.BUS else (0 if m.transport == Transport.METRO else -1),
                m.destination,
            ),
        )

    ctrl = GameController()
    session = CLIGameSession(
        controller=ctrl,
        input_fn=_make_scripted_input(human_moves),
        output_fn=outputs.append,
        opponent_move_fn=_safe_north_detective,
    )

    session.run(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.HARD,
        mr_x_start=26,
        detective_starts=(4, 12, 16),
    )

    full_text = "\n".join(outputs)
    assert "Your Tickets (Mr. X)" in full_text
    assert "Winner: MR_X" in full_text
    assert ctrl.state is not None
    assert ctrl.state.is_game_over is True
    assert ctrl.state.winner == Role.MR_X
    assert ctrl.state.round_num == 20


def test_invalid_inputs_and_ticket_exhaustion_preserve_state() -> None:
    """Invalid selections in CLI must show an error without crashing or mutating state."""
    outputs: list[str] = []
    ctrl = GameController()

    # Give Mr. X at node 1 only 1 TAXI ticket (no BUS/METRO) and run Mode B.
    # On Round 1, test invalid inputs first, then make a valid TAXI move to node 2,
    # and verify state stayed intact across every invalid attempt.
    scripted_inputs = [
        "",               # Empty input
        "not_a_number",   # Non-numeric node
        "999",            # Unknown node
        "2 FLY",          # Invalid transport
        "2 BUS",          # Valid node, but 0 BUS tickets (or no BUS edge 1->2)
        "4",              # Detective occupies node 4 (cannot move onto detective!)
        "2 TAXI",         # Valid move!
        "quit",           # Exit cleanly on Round 2
    ]

    # Wait: start_new_game is called inside session.run, so we test try_apply_move + CLI parsing.
    session = CLIGameSession(
        controller=ctrl,
        input_fn=_make_scripted_input(scripted_inputs),
        output_fn=outputs.append,
    )

    # Pre-check try_apply_move preserves state on invalid moves directly as well.
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=1,
        detective_starts=(4, 16, 31),
        mr_x_tickets={Transport.TAXI: 1, Transport.BUS: 0, Transport.METRO: 0},
    )
    ok, outcome, err = ctrl.try_apply_move(Move("mr_x", 4, Transport.TAXI))
    assert ok is False
    assert outcome is None
    assert "detective" in err.lower()
    assert state.mr_x.position == 1
    assert state.mr_x.tickets[Transport.TAXI] == 1
    assert state.round_num == 1

    # Now run CLI loop with invalid inputs followed by valid move then quit.
    session.run(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=1,
        detective_starts=(4, 16, 31),
    )
    full_text = "\n".join(outputs)
    assert "Invalid node number" in full_text
    assert "Unknown transport 'FLY'" in full_text
    assert "Illegal move:" in full_text
    assert "Exited match." in full_text
    assert ctrl.state is not None
    assert ctrl.state.round_num == 2
    assert ctrl.state.mr_x.position == 2


def test_mode_b_ticket_exhaustion_defeat_and_match_restart() -> None:
    """Test Mode B ticket exhaustion defeat, menu recovery, and match restart."""
    # Part 1: Direct controller restart_game() verification
    ctrl = GameController()
    state1 = ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.MEDIUM,
        mr_x_start=20,
        detective_starts=(4, 16, 31),
    )
    ctrl.apply_move(Move("mr_x", 19, Transport.TAXI))
    assert state1.mr_x.tickets[Transport.TAXI] == 9

    state2 = ctrl.restart_game(rng_seed=99)
    assert state2 is not state1
    assert state2.round_num == 1
    assert state2.active_player_idx == 0
    assert state2.mr_x.tickets[Transport.TAXI] == 10
    assert state2.mode == GameMode.HUMAN_DETECTIVES
    assert state2.difficulty == Difficulty.MEDIUM

    # Part 2: Mid-game 'restart' in CLI resets round and tickets cleanly
    outputs: list[str] = []
    ctrl_cli = GameController()
    session = CLIGameSession(
        controller=ctrl_cli,
        input_fn=_make_scripted_input(["2 TAXI", "restart", "quit"]),
        output_fn=outputs.append,
    )
    session.run(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=1,
        detective_starts=(4, 16, 31),
    )
    text = "\n".join(outputs)
    assert "Match restarted" in text
    assert ctrl_cli.state is not None
    assert ctrl_cli.state.round_num == 1
    assert ctrl_cli.state.mr_x.tickets[Transport.TAXI] == 10

    # Part 3: Menu prompt validation + post-game restart ('y') + quit ('n')
    menu_outputs: list[str] = []
    menu_session = CLIGameSession(
        controller=GameController(),
        input_fn=_make_scripted_input(["x", "2", "0", "3", "quit"]),
        output_fn=menu_outputs.append,
    )
    menu_session.run(rng_seed=42)
    menu_text = "\n".join(menu_outputs)
    assert "Invalid choice. Please enter 1 or 2." in menu_text
    assert "Invalid choice. Please enter 1, 2, or 3." in menu_text
    assert "Exited match." in menu_text

    # Part 4: Mode B human Mr. X exhausts TAXI tickets on a TAXI-only node -> Detectives win
    exhaust_ctrl = GameController()
    exhaust_state = exhaust_ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=4,  # Neighbor 1 has only TAXI edges; 4->1 spends last TAXI ticket if forced
        detective_starts=(5, 16, 31),
        mr_x_tickets={Transport.TAXI: 1, Transport.BUS: 0, Transport.METRO: 0},
    )
    assert exhaust_state.mr_x.tickets[Transport.TAXI] == 1
    ok, _, err = exhaust_ctrl.try_apply_move(Move("mr_x", 1, Transport.TAXI))
    assert ok is True and err == ""
    while not exhaust_state.is_game_over and exhaust_state.current_player.role == Role.DETECTIVE:
        det_moves = [
            m for m in exhaust_ctrl.get_legal_moves_for_current_player()
            if m.destination != exhaust_state.mr_x.position
        ]
        exhaust_ctrl.apply_move(det_moves[0])
    assert exhaust_state.is_game_over is True
    assert exhaust_state.winner == Role.DETECTIVE
    assert "no legal moves" in exhaust_state.game_over_reason


@pytest.mark.parametrize("difficulty", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
def test_ai_mode_a_all_difficulties_complete_cleanly(difficulty: Difficulty) -> None:
    """Mode A: AI Mr. X plays legally across all difficulties until match end."""
    ctrl = GameController()
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=difficulty,
        mr_x_start=20,
        detective_starts=(4, 16, 31),
    )
    pf = Pathfinder(ctrl.graph)

    while not state.is_game_over:
        if state.current_player.role == Role.MR_X:
            before_tickets = dict(state.mr_x.tickets)
            outcome, trace = ctrl.step_ai_turn()
            assert trace.actor_id == "mr_x"
            assert trace.chosen_move == outcome.move
            assert state.mr_x.tickets[outcome.move.transport] == (
                before_tickets[outcome.move.transport] - 1
            )
            if difficulty == Difficulty.EASY:
                assert trace.search_depth == 1
                assert "Easy" in trace.algorithm_used
            elif difficulty == Difficulty.MEDIUM:
                assert trace.search_depth == 1
                assert "Medium" in trace.algorithm_used
            else:
                assert trace.search_depth == config.HARD_MR_X_DEPTH
                assert "Alpha-Beta" in trace.algorithm_used
        else:
            # Human detectives move greedily toward the top belief node using PublicGameView.
            view = ctrl.get_public_view()
            assert view.belief_state is not None
            target = view.belief_state.get_highest_probability_node()
            legal = ctrl.get_legal_moves_for_current_player()
            best_det_move = min(
                legal,
                key=lambda m: (
                    pf.distance(m.destination, target) or 99,
                    m.destination,
                    m.transport.value,
                ),
            )
            ctrl.apply_move(best_det_move)

    assert state.is_game_over is True
    assert state.winner in (Role.MR_X, Role.DETECTIVE)


@pytest.mark.parametrize("difficulty", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
def test_ai_mode_b_all_difficulties_complete_cleanly(difficulty: Difficulty) -> None:
    """Mode B: AI Detectives play legally across all difficulties using PublicGameView."""
    ctrl = GameController()
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=difficulty,
        mr_x_start=26,
        detective_starts=(4, 16, 31),
    )
    pf = Pathfinder(ctrl.graph)

    while not state.is_game_over:
        if state.current_player.role == Role.MR_X:
            # Human Mr. X picks a valid evasive move maximizing distance from detectives.
            legal = ctrl.get_legal_moves_for_current_player()
            det_pos = state.detective_positions
            evasive = max(
                legal,
                key=lambda m: (
                    min(pf.distance(m.destination, d) or 99 for d in det_pos),
                    len(ctrl.graph.get_neighbor_ids(m.destination)),
                    -m.destination,
                ),
            )
            ctrl.apply_move(evasive)
        else:
            ai_results = ctrl.run_ai_turns_until_human_or_over()
            assert len(ai_results) >= 1
            for outcome, trace in ai_results:
                assert trace.actor_id.startswith("detective_")
                assert trace.chosen_move == outcome.move
                if difficulty == Difficulty.EASY:
                    assert trace.search_depth == 1
                    assert "Easy" in trace.algorithm_used
                elif difficulty == Difficulty.MEDIUM:
                    assert trace.search_depth == 1
                    assert "Belief-State" in trace.algorithm_used
                else:
                    assert trace.search_depth == config.HARD_DETECTIVE_DEPTH
                    assert "Multi-Hypothesis Alpha-Beta" in trace.algorithm_used

    assert state.is_game_over is True
    assert state.winner in (Role.MR_X, Role.DETECTIVE)


def test_hard_detective_uses_multiple_belief_hypotheses_over_single_top_node() -> None:
    """Hard Detective AI must evaluate top-3 belief hypotheses, not just the single top one."""
    ctrl = GameController()
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.EASY,
        mr_x_start=15,
        detective_starts=(4, 14, 31),
    )
    # Advance Mr. X turn cleanly, then set up a controlled BeliefState where:
    # - Node 1 (west) has 34% (highest single node)
    # - Node 15 and Node 18 (east, right next to Detective 2 at Node 14!) have 33% + 33% = 66%!
    ctrl.apply_move(Move("mr_x", 18, Transport.TAXI))
    # Skip D1 (move 4 -> 5) so it is D2's turn at Node 14
    ctrl.apply_move(Move("detective_1", 5, Transport.TAXI))
    assert state.current_player.id == "detective_2"

    # Inject a mathematically valid BeliefState reflecting {1: 0.34, 15: 0.33, 18: 0.33}
    state.belief_state = BeliefState({1: 0.34, 15: 0.33, 18: 0.33})
    view = ctrl.get_public_view()

    easy_trace = ctrl.ai_manager.choose_detective_move(
        state.detectives[1], view, Difficulty.EASY
    )
    hard_trace = ctrl.ai_manager.choose_detective_move(
        state.detectives[1], view, Difficulty.HARD
    )

    # Easy targets ONLY Node 1 (34%), heading west (e.g., toward 11 or 13).
    assert easy_trace.chosen_move.destination != 15
    assert "N1" in easy_trace.reason_summary or "Node 1" in easy_trace.reason_summary

    # Hard evaluates {1 (34%), 15 (33%), 18 (33%)} via expected value and intercepts East (15)!
    assert hard_trace.chosen_move.destination == 15
    assert "N1" in hard_trace.reason_summary
    assert "N15" in hard_trace.reason_summary
    assert "N18" in hard_trace.reason_summary
    assert hard_trace.nodes_explored > easy_trace.nodes_explored


def test_step_ai_turn_guard_and_mr_x_difficulty_separation() -> None:
    """Verify step_ai_turn guards human turns and Hard Mr. X runs real Alpha-Beta."""
    ctrl = GameController()
    state = ctrl.start_new_game(
        mode=GameMode.HUMAN_MR_X,
        difficulty=Difficulty.HARD,
        mr_x_start=20,
        detective_starts=(4, 16, 31),
    )
    with pytest.raises(RuntimeError, match="human-controlled"):
        ctrl.step_ai_turn()

    # Compare Easy vs Hard Mr. X on a tactical state where Easy walks near danger
    ctrl_mode_a = GameController()
    a_state = ctrl_mode_a.start_new_game(
        mode=GameMode.HUMAN_DETECTIVES,
        difficulty=Difficulty.HARD,
        mr_x_start=14,
        detective_starts=(10, 13, 29),
    )
    a_state.difficulty = Difficulty.EASY
    easy_x = ctrl_mode_a.ai_manager.choose_mr_x_move(a_state)
    a_state.difficulty = Difficulty.HARD
    hard_x = ctrl_mode_a.ai_manager.choose_mr_x_move(a_state)

    assert easy_x.search_depth == 1
    assert hard_x.search_depth == config.HARD_MR_X_DEPTH
    assert hard_x.nodes_explored > easy_x.nodes_explored
    assert hard_x.pruned_count > 0
    assert hard_x.chosen_move in RulesEngine.get_legal_moves(
        ctrl_mode_a.graph, a_state.mr_x, a_state.detective_positions
    )
