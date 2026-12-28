"""Mr. X must budget tickets instead of stranding himself mid-game."""
import pytest

from main import CLIGameSession, ai_opponent_move
from src.ai.pathfinding import Pathfinder
from src.core.map_loader import load_default_city_map
from src.core.models import Difficulty, GameMode, Role, Transport
from src.core.rules import RulesEngine
from src.engine.game_controller import GameController

T, B, M = Transport.TAXI, Transport.BUS, Transport.METRO


def test_endurance_matches_simple_cases():
    paths = Pathfinder(load_default_city_map())
    assert paths.ticket_endurance(20, {T: 10, B: 7, M: 5}) == 22
    assert paths.ticket_endurance(20, {}) == 0
    # Station 1 has only taxi links: other tickets are useless until he leaves it.
    assert paths.ticket_endurance(1, {T: 0, B: 7, M: 5}) == 0
    assert paths.ticket_endurance(1, {T: 3}) == 3


@pytest.mark.parametrize("difficulty", [Difficulty.EASY, Difficulty.MEDIUM])
def test_mr_x_keeps_enough_tickets_when_not_chased(difficulty):
    """With passive detectives he must be able to play all 20 rounds.

    The original Easy AI ran out of usable tickets around round 11.
    """
    controller = GameController()
    for start in (20, 26, 34, 50, 55, 60):
        controller.start_new_game(GameMode.HUMAN_DETECTIVES, difficulty, mr_x_start=start)
        state = controller.state
        while not state.is_game_over and state.round_num < 20:
            controller.step_ai_turn()
            while not state.is_game_over and state.current_player.role == Role.DETECTIVE:
                # Shuffle on the spot: never step onto Mr. X.
                moves = [m for m in controller.get_legal_moves_for_current_player()
                         if m.destination != state.mr_x.position]
                controller.apply_move(moves[0])
        assert state.round_num == 20, (start, state.game_over_reason)
        assert RulesEngine.get_legal_moves(state.graph, state.mr_x, state.detective_positions)


def test_cli_opponent_uses_the_real_ai():
    controller = GameController()
    controller.start_new_game(GameMode.HUMAN_DETECTIVES, Difficulty.HARD, mr_x_start=20)
    expected = controller.ai_manager.choose_mr_x_move(controller.state).chosen_move
    assert ai_opponent_move(controller) == expected
    assert controller.state.mr_x.position == 20  # Choosing must not move anyone.

    lines = []
    session = CLIGameSession(controller, input_fn=lambda _: "quit", output_fn=lines.append,
                             opponent_move_fn=ai_opponent_move)
    session.run(GameMode.HUMAN_DETECTIVES, Difficulty.MEDIUM, mr_x_start=20)
    assert any("Mr. X traveled by" in line for line in lines)
