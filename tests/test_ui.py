"""Phase 9 UI tests: screens, clicks, resizing, AI non-blocking flow, and security."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pygame
import pytest

from src.core.models import Difficulty, GameMode, Role, Transport
from src.engine.game_controller import GameController
from src.ui.app import ScotlandYardApp, ScreenState


def _click(app: ScotlandYardApp, pos: tuple[int, int]) -> None:
    app.draw(pos)
    event = pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": pos, "button": 1})
    app.handle_event(event)
    app.draw(pos)


def _find_button(buttons: list, action_id: str):
    for btn in buttons:
        if btn.action_id == action_id:
            return btn
    raise AssertionError(f"Button '{action_id}' not found in {[b.action_id for b in buttons]}")


def _wait_for_ai_turns(app: ScotlandYardApp, max_iters: int = 300) -> None:
    """Pump app.update() until all sequential AI turns finish or human/game-over arrives."""
    for _ in range(max_iters):
        app.update()
        app.draw()
        state = app.controller.state
        if state is None or state.is_game_over:
            return
        if app._ai_future is None and app.controller.get_current_player().is_human:
            return
        time.sleep(0.005)
    raise AssertionError("Timed out waiting for non-blocking AI turns in UI.")


def _open_menu(app: ScotlandYardApp) -> None:
    app.draw((-1, -1))
    _click(app, _find_button(app.hud_panel.buttons, "options").rect.center)
    app.draw((-1, -1))


def _use_menu(app: ScotlandYardApp, *actions: str) -> None:
    """Press these buttons in the Menu, then close it if it is still open."""
    _open_menu(app)
    for action in actions:
        _click(app, _find_button(app.modal_buttons, action).rect.center)
        app.draw((-1, -1))
    if app.modal == "options":
        _click(app, _find_button(app.modal_buttons, "modal_close").rect.center)
        app.draw((-1, -1))


def test_menu_instructions_and_window_resize() -> None:
    """Verify Menu -> Instructions -> Menu transitions and dynamic window resizing."""
    app = ScotlandYardApp(headless=True, ai_step_delay_ms=0)
    try:
        assert app.screen_state == ScreenState.MENU
        app.draw()

        inst_btn = _find_button(app.menu_buttons, "instructions")
        _click(app, inst_btn.rect.center)
        assert app.screen_state == ScreenState.INSTRUCTIONS

        back_btn = _find_button(app.instructions_buttons, "back_menu")
        _click(app, back_btn.rect.center)
        assert app.screen_state == ScreenState.MENU

        # Resize window smaller and larger
        app.handle_event(pygame.event.Event(pygame.VIDEORESIZE, {"w": 1060, "h": 720}))
        app.draw()
        assert app.window_size == (1060, 720)

        app.handle_event(pygame.event.Event(pygame.VIDEORESIZE, {"w": 1400, "h": 880}))
        app.draw()
        assert app.window_size == (1400, 880)
    finally:
        app.shutdown()


def test_mode_a_gameplay_ui_reveals_security_and_restart() -> None:
    """Mode A UI plays cleanly, blocks illegal clicks, hides Mr. X until R3, and restarts."""
    app = ScotlandYardApp(headless=True, ai_step_delay_ms=0)
    app.quick_move_mode = True
    try:
        app.draw()
        _click(app, _find_button(app.menu_buttons, "mode:detectives").rect.center)
        _click(app, _find_button(app.menu_buttons, "diff:HARD").rect.center)
        assert app.selected_mode == GameMode.HUMAN_DETECTIVES
        assert app.selected_difficulty == Difficulty.HARD

        # Start fixed match for deterministic node-click testing
        app.start_match(mr_x_start=20, detective_starts=(4, 16, 31))
        assert app.screen_state == ScreenState.PLAYING

        # Mr. X AI moves covertly on Round 1 via non-blocking worker
        _wait_for_ai_turns(app)
        state = app.controller.state
        assert state is not None
        assert state.round_num == 1
        assert state.current_player.id == "detective_1"

        # UI Security Checks: Mode A never exposes hidden Mr. X pos or Mr. X AI trace
        assert app._get_safe_human_mr_x_pos() is None
        view = app.controller.get_public_view()
        assert view.revealed_mr_x_position is None
        assert view.last_ai_trace is None

        # Clicking an illegal distant node (e.g., node 36 from D1 at 4) gives error without state change
        app.draw()
        illegal_pos = app.map_renderer.get_node_screen_pos(36)
        _click(app, illegal_pos)
        assert app.status_is_error is True
        assert state.detectives[0].position == 4

        # Finish Rounds 1, 2, and enter Round 3 reveal via 1-Click & Transport Filter UI
        for round_target in (1, 2, 3):
            if round_target > 1:
                _wait_for_ai_turns(app)
            if round_target == 3 and not state.is_game_over:
                # Right after Mr. X moves on Round 3, exact position MUST be revealed in PublicGameView!
                rev_view = app.controller.get_public_view()
                assert rev_view.revealed_mr_x_position == state.mr_x.position
                break

            while not state.is_game_over and state.current_player.is_human:
                app.draw()
                legal_grouped = app.controller.get_legal_moves_grouped()
                # Pick a non-capturing legal destination so we reach Round 3 reveal
                dest = next(
                    (d for d in legal_grouped if d != state.mr_x.position),
                    next(iter(legal_grouped)),
                )
                transports = legal_grouped[dest]
                _click(app, app.map_renderer.get_node_screen_pos(dest))
                if len(transports) > 1:
                    assert app.selected_destination == dest
                    pick_btn = _find_button(
                        app.map_renderer.floating_buttons,
                        f"pick_transport:{transports[0].value}",
                    )
                    _click(app, pick_btn.rect.center)
                assert app.selected_destination is None

        # Hide a kind of route, show it again, then travel in one click on D1's turn
        app.start_match(
            mode=GameMode.HUMAN_DETECTIVES,
            difficulty=Difficulty.EASY,
            mr_x_start=20,
            detective_starts=(4, 16, 31),
        )
        _wait_for_ai_turns(app)
        app.draw()
        _use_menu(app, "filter:TAXI")
        assert app.hidden_routes == {Transport.TAXI} and 5 not in app.current_scene().legal
        _use_menu(app, "filter:TAXI")
        assert not app.hidden_routes
        _click(app, app.map_renderer.get_node_screen_pos(5))
        assert app.controller.state is not None
        assert app.controller.state.detectives[0].position == 5

        # Restart, in the Menu, resets cleanly to Round 1
        _open_menu(app)
        restart_btn = _find_button(app.modal_buttons, "restart_game")
        _click(app, restart_btn.rect.center)
        assert app.controller.state is not None
        assert app.controller.state.round_num == 1
    finally:
        app.shutdown()


@pytest.mark.parametrize("difficulty", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
def test_mode_b_all_difficulties_transport_selection_and_game_over(
    difficulty: Difficulty,
) -> None:
    """Mode B UI supports transport choice, AI explanation traces, and Game Over modal."""
    app = ScotlandYardApp(headless=True, ai_step_delay_ms=0)
    app.quick_move_mode = True
    try:
        app.start_match(
            mode=GameMode.HUMAN_MR_X,
            difficulty=difficulty,
            mr_x_start=20,
            detective_starts=(4, 16, 31),
        )
        state = app.controller.state
        assert state is not None
        assert app._get_safe_human_mr_x_pos() == 20

        # Click Node 8 (reachable from 20 via TAXI, BUS, METRO) -> opens floating picker!
        app.draw()
        _click(app, app.map_renderer.get_node_screen_pos(8))
        assert app.selected_destination == 8
        metro_btn = _find_button(app.map_renderer.floating_buttons, "pick_transport:METRO")
        _click(app, metro_btn.rect.center)

        assert state.mr_x.position == 8
        assert state.mr_x.tickets[Transport.METRO] == 4

        # Let all 3 AI detectives step asynchronously
        _wait_for_ai_turns(app)
        if not state.is_game_over:
            view = app.controller.get_public_view()
            assert view.last_ai_trace is not None
            assert view.last_ai_trace.actor_id.startswith("detective_")

        # Hiding taxi and metro leaves one ride from 20 to 8, so one click takes the bus.
        app.start_match(
            mode=GameMode.HUMAN_MR_X,
            difficulty=difficulty,
            mr_x_start=20,
            detective_starts=(4, 16, 31),
        )
        app.draw()
        _use_menu(app, "filter:TAXI", "filter:METRO")
        assert app.hidden_routes == {Transport.TAXI, Transport.METRO}
        _click(app, app.map_renderer.get_node_screen_pos(8))
        assert app.controller.state is not None
        assert app.controller.state.mr_x.position == 8
        assert app.controller.state.mr_x.tickets[Transport.BUS] == 6
        assert app.hidden_routes   # Stays as you set it for the next turn.

        # Also verify Confirm Mode ('C' key) preserves Preview -> Confirm workflow cleanly,
        # and verify AI Info / Beliefs toggles work without affecting state.
        app.start_match(
            mode=GameMode.HUMAN_MR_X,
            difficulty=difficulty,
            mr_x_start=2,
            detective_starts=(8, 16, 31),
        )
        app.draw()
        _use_menu(app, "details")
        assert app.modal == "details"
        _click(app, _find_button(app.modal_buttons, "modal_close").rect.center)
        # The redesign shows this from the start, so the button first hides it.
        assert app.show_belief_overlay is True
        _use_menu(app, "settings", "set:suspects")
        assert app.show_belief_overlay is False
        _click(app, _find_button(app.modal_buttons, "set:suspects").rect.center)
        _click(app, _find_button(app.modal_buttons, "modal_close").rect.center)
        assert app.show_belief_overlay is True
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_c}))
        assert app.quick_move_mode is False
        _click(app, app.map_renderer.get_node_screen_pos(5))
        assert app.selected_destination == 5
        _click(app, _find_button(app.hud_panel.buttons, "confirm_move").rect.center)
        assert app.controller.state.mr_x.position == 5
        _wait_for_ai_turns(app)

        # If detectives didn't capture immediately on Round 1 (e.g. Easy targeted elsewhere),
        # trigger capture cleanly in Round 1/2 or move Mr. X next to D1 to finish test deterministically.
        if app.screen_state != ScreenState.GAME_OVER:
            ctrl = app.controller
            assert ctrl.state is not None
            # Move Mr. X adjacent to Detective 1 and let D1 capture on a 1.0 reveal round
            ctrl.state.round_num = 3
            ctrl.state.active_player_idx = 0
            d1_pos = ctrl.state.detectives[0].position
            d1_nbr = next(
                e.target
                for e in ctrl.graph.get_neighbors(d1_pos)
                if e.target not in ctrl.state.detective_positions
            )
            ctrl.state.mr_x.position = d1_nbr
            # Verify Game Over modal renders cleanly when game ends
            ctrl._end_game(Role.DETECTIVE, "Test capture complete.")
            app.update()

        assert app.screen_state == ScreenState.GAME_OVER
        app.draw()
        play_again = _find_button(app.gameover_buttons, "play_again")
        _click(app, play_again.rect.center)
        assert app.screen_state == ScreenState.PLAYING
        assert app.controller.state is not None
        assert app.controller.state.round_num == 1
    finally:
        app.shutdown()


def test_ui_ai_threading_single_task_frozen_view_and_exception_safety() -> None:
    """Verify single in-flight AI task, frozen snapshot drawing, and exception handling."""
    app = ScotlandYardApp(headless=True, ai_step_delay_ms=0)
    try:
        app.start_match(
            mode=GameMode.HUMAN_DETECTIVES,
            difficulty=Difficulty.MEDIUM,
            mr_x_start=20,
            detective_starts=(4, 16, 31),
        )
        gate = threading.Event()
        calls = 0
        orig_step = app.controller.step_ai_turn

        def _gated_step():
            nonlocal calls
            calls += 1
            gate.wait(timeout=2.0)
            return orig_step()

        app.controller.step_ai_turn = _gated_step  # type: ignore[method-assign]

        # First update launches exactly one background AI worker
        app.update()
        assert app._ai_future is not None
        assert app._frozen_view is not None

        # Subsequent updates & draws while AI is running must not spawn a 2nd task
        # and must draw safely without touching mutable state.
        for _ in range(10):
            app.update()
            app.draw()
        assert calls == 1

        # Map clicks during AI execution must be safely ignored
        app.handle_event(
            pygame.event.Event(
                pygame.MOUSEBUTTONDOWN,
                {"pos": app.map_renderer.get_node_screen_pos(5), "button": 1},
            )
        )
        assert app.selected_destination is None

        # Release worker and finish turn
        gate.set()
        _wait_for_ai_turns(app)
        assert calls == 1
        assert app._ai_future is None
        assert app.controller.state is not None
        assert app.controller.state.current_player.id == "detective_1"

        # Now verify worker exception is caught safely without crashing Pygame
        def _failing_step():
            raise RuntimeError("simulated worker failure")

        # Advance human turns to trigger next AI turn
        while app.controller.get_current_player().is_human:
            legal = app.controller.get_legal_moves_for_current_player()
            app.controller.apply_move(
                next(m for m in legal if m.destination != app.controller.state.mr_x.position)
            )
        app.controller.step_ai_turn = _failing_step  # type: ignore[method-assign]
        app.update()
        for _ in range(50):
            app.update()
            if app._ai_future is None:
                break
            time.sleep(0.005)
        assert app._ai_future is None
        assert app.status_is_error is True
        assert "simulated worker failure" in app.status_message
    finally:
        app.shutdown()


def test_ui_restart_menu_and_shutdown_while_ai_active() -> None:
    """Restarting, returning to menu, or closing mid-AI must never corrupt a new match."""
    app = ScotlandYardApp(headless=True, ai_step_delay_ms=0)
    try:
        app.start_match(
            mode=GameMode.HUMAN_DETECTIVES,
            difficulty=Difficulty.MEDIUM,
            mr_x_start=20,
            detective_starts=(4, 16, 31),
        )
        gate = threading.Event()
        orig_step = app.controller.step_ai_turn

        def _slow_step():
            gate.wait(timeout=2.0)
            return orig_step()

        app.controller.step_ai_turn = _slow_step  # type: ignore[method-assign]
        app.update()
        assert app._ai_future is not None

        # Release the old worker slightly after clicking restart/menu
        timer = threading.Timer(0.03, gate.set)
        timer.start()
        app.draw()
        _open_menu(app)
        restart_btn = _find_button(app.modal_buttons, "restart_game")
        _click(app, restart_btn.rect.center)
        timer.join(timeout=1.0)

        # New match must start cleanly at Round 1 with fresh Mr. X tickets (10 TAXI)
        assert app._ai_future is None
        assert app.controller.state is not None
        assert app.controller.state.round_num == 1
        assert app.controller.state.mr_x.tickets[Transport.TAXI] == 10

        # Test closing during active AI worker (shutdown waits cleanly)
        gate.clear()
        app.controller.step_ai_turn = _slow_step  # type: ignore[method-assign]
        app.update()
        assert app._ai_future is not None
        timer2 = threading.Timer(0.03, gate.set)
        timer2.start()
        app.shutdown()
        timer2.join(timeout=1.0)
    finally:
        app.shutdown()


def _press(app: ScotlandYardApp, *keys: int) -> None:
    for key in keys:
        app.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": key, "mod": 0}))
        app.draw((-1, -1))


def _focus(app: ScotlandYardApp, action_id: str) -> None:
    """Reach a button with the Tab key alone."""
    for _ in range(80):
        _press(app, pygame.K_TAB)
        if app.focus == action_id:
            return
    raise AssertionError(f"Tab never reached {action_id}")


@pytest.fixture
def app():
    game = ScotlandYardApp(headless=True, ai_step_delay_ms=0)
    game.draw((-1, -1))
    yield game
    game.shutdown()


def test_every_screen_works_from_the_keyboard(app) -> None:
    """Menu, settings, rules, a move and the result need no mouse."""
    _focus(app, "settings")
    _press(app, pygame.K_RETURN)
    assert app.modal == "settings"
    _focus(app, "set:calm")
    _press(app, pygame.K_SPACE)
    assert app.calm is True
    _press(app, pygame.K_ESCAPE)
    assert app.modal is None
    _focus(app, "instructions")
    _press(app, pygame.K_RETURN)
    assert app.screen_state == ScreenState.INSTRUCTIONS
    _press(app, pygame.K_ESCAPE)
    _focus(app, "mode:mr_x")
    _press(app, pygame.K_RETURN)
    _focus(app, "play")
    _press(app, pygame.K_RETURN)
    assert app.screen_state == ScreenState.PLAYING
    before = app.controller.state.mr_x.position
    app.draw((-1, -1))
    _focus(app, next(b.action_id for b in app.hud_panel.buttons if b.action_id.startswith("quick_move:")))
    _press(app, pygame.K_RETURN)
    assert app.focus == "confirm_move" and app.controller.state.mr_x.position == before
    _press(app, pygame.K_RETURN)
    assert app.controller.state.mr_x.position != before
    app.controller._end_game(Role.DETECTIVE, "Test.")
    _wait_for_ai_turns(app)
    app.update()
    assert app.screen_state == ScreenState.GAME_OVER
    app.draw((-1, -1))
    _press(app, pygame.K_LEFT)
    assert app.replay_round == 0
    _focus(app, "play_again")
    _press(app, pygame.K_RETURN)
    assert app.screen_state == ScreenState.PLAYING


def test_leaving_a_match_asks_first_and_the_menu_can_resume(app) -> None:
    app.start_match(GameMode.HUMAN_DETECTIVES, Difficulty.EASY, 20, (4, 16, 31))
    _wait_for_ai_turns(app)
    state = app.controller.state
    state.round_num = 2
    _press(app, pygame.K_r)
    assert app.modal == "confirm" and app.controller.state is state
    _press(app, pygame.K_RETURN)   # "Keep playing" has the focus.
    assert app.modal is None and app.controller.state is state
    _use_menu(app, "goto_menu")
    assert app.screen_state == ScreenState.MENU
    _click(app, _find_button(app.menu_buttons, "play").rect.center)
    assert app.modal == "confirm"
    _click(app, _find_button(app.modal_buttons, "modal_close").rect.center)
    _click(app, _find_button(app.menu_buttons, "mode:mr_x").rect.center)
    _click(app, _find_button(app.menu_buttons, "resume").rect.center)
    assert app.controller.state is state and app.selected_mode == GameMode.HUMAN_DETECTIVES
    _press(app, pygame.K_r)
    _click(app, _find_button(app.modal_buttons, "confirm_leave").rect.center)
    assert app.controller.state is not state and app.controller.state.round_num == 1


def test_failed_ai_turn_waits_for_try_again(app) -> None:
    app.start_match(GameMode.HUMAN_DETECTIVES, Difficulty.EASY, 20, (4, 16, 31))
    working, calls = app.controller.step_ai_turn, []

    def failing():
        calls.append(1)
        raise RuntimeError("stuck")

    app.controller.step_ai_turn = failing
    for _ in range(60):
        app.update()
        app.draw((-1, -1))
        time.sleep(0.002)
    assert len(calls) == 1 and app.ai_failed
    app.controller.step_ai_turn = working
    _click(app, app._toast_button.rect.center)
    _wait_for_ai_turns(app)
    assert not app.ai_failed and len(app.controller.state.mr_x_log) == 1


def test_tutorial_advances_with_each_move(app) -> None:
    _click(app, _find_button(app.menu_buttons, "learn").rect.center)
    assert app.selected_mode == GameMode.HUMAN_DETECTIVES
    _wait_for_ai_turns(app)
    lessons = []
    while app.coach < 3:
        lessons.append(app.lesson())
        taken = app.controller.state.mr_x.position
        station, rides = next((s, r) for s, r in app.controller.get_legal_moves_grouped().items() if s != taken)
        app._act(f"quick_move:{station}:{rides[0].value}")
        app._act("confirm_move")
    assert len(set(lessons)) == 3
    _wait_for_ai_turns(app)
    app.draw((-1, -1))
    app._act("coach_done")
    assert app.lesson() == ""


@pytest.mark.parametrize("size", [(1040, 680), (1280, 800), (1920, 1080)])
def test_layout_keeps_every_control_inside_the_window(app, size) -> None:
    app.handle_event(pygame.event.Event(pygame.VIDEORESIZE, {"w": size[0], "h": size[1]}))
    window = pygame.Rect((0, 0), size)
    app.draw((-1, -1))
    assert all(window.contains(b.rect) for b in app.menu_buttons)
    app._act("instructions")
    app.draw((-1, -1))
    assert all(window.contains(b.rect) for b in app.instructions_buttons)
    app.start_match(GameMode.HUMAN_MR_X, Difficulty.EASY, 20, (4, 16, 31))
    app.draw((-1, -1))
    fixed = [b for b in app.hud_panel.buttons if b.clip is None]
    assert all(window.contains(b.rect) for b in fixed)
    assert not any(a.rect.colliderect(b.rect) for i, a in enumerate(fixed) for b in fixed[i + 1:])
    # Even the busiest station keeps its last destination reachable by keyboard.
    last = [b for b in app.hud_panel.buttons if b.action_id.startswith("quick_move:")][-1].action_id
    _focus(app, last)
    spot = _find_button(app.hud_panel.buttons, last)
    assert app.hud_panel.panel.contains(spot.rect)
    for station in app.map_renderer.stations:
        assert app.map_renderer.rect.collidepoint(app.map_renderer.get_node_screen_pos(station))


def test_desktop_scene_never_carries_a_hidden_position(app) -> None:
    """Moving a hidden Mr. X changes nothing the detectives' screen is built from."""
    app.start_match(GameMode.HUMAN_DETECTIVES, Difficulty.HARD, 20, (4, 16, 31))
    _wait_for_ai_turns(app)
    scene = app.current_scene()
    assert scene.mr_x_pos is None and scene.recap is None and scene.explain is None
    app.draw((-1, -1))
    app.calm = True
    app.draw((-1, -1))

    def pictures() -> list[bytes]:
        shots = []
        for app.modal in (None, "options", "help", "details"):
            app.draw((-1, -1))
            shots.append(pygame.image.tobytes(app.screen, "RGB"))
        app.modal = None
        return shots
    before = pictures()
    app.controller.state.mr_x.position = 57
    app._scene = None
    assert app.current_scene() == scene
    assert pictures() == before


def test_zoom_keeps_stations_clickable(app) -> None:
    app.start_match(GameMode.HUMAN_MR_X, Difficulty.EASY, 20, (4, 16, 31))
    app.draw((-1, -1))
    app._act("zoom_in")
    app.map_renderer.focus(20)
    app.draw((-1, -1))
    for station in (20, 8):
        assert app.map_renderer.hit_test(app.map_renderer.get_node_screen_pos(station)) == station
    app._act("zoom_fit")
    assert app.map_renderer.zoom == 1


def test_playing_screen_holds_only_the_next_move(app) -> None:
    app.start_match(GameMode.HUMAN_MR_X, Difficulty.EASY, 20, (4, 16, 31))
    app.draw((-1, -1))
    rides = {f"quick_move:{n}:{t.value}": f"{t.value.title()} → {n}"
             for n, kinds in app.controller.get_legal_moves_grouped().items() for t in kinds}
    shown = {b.action_id: b.label for b in app.hud_panel.buttons}
    assert shown == {"help": "Help", "options": "Menu", "details": "See all", **rides}
    _act = next(iter(rides))
    _click(app, _find_button(app.hud_panel.buttons, _act).rect.center)
    app.draw((-1, -1))
    assert _find_button(app.hud_panel.buttons, "confirm_move").label == "Confirm Move"


@pytest.mark.parametrize("mode", [GameMode.HUMAN_MR_X, GameMode.HUMAN_DETECTIVES])
def test_a_reveal_is_announced_and_stays_in_the_trail(app, mode) -> None:
    app.start_match(mode, Difficulty.EASY, 55, (4, 16, 31), rng_seed=3)
    state = app.controller.state
    deadline = time.monotonic() + 10
    while not state.reveal_history or app._ai_future is not None:
        assert time.monotonic() < deadline
        if app._ai_future is not None or not app.controller.get_current_player().is_human:
            app.update()
            app.draw((-1, -1))
            continue
        app.draw((-1, -1))
        assert not app._spotted(app.current_scene())
        assert not any(b.action_id.startswith("reveal:") for b in app.hud_panel.buttons)
        station, rides = next(iter(app.controller.get_legal_moves_grouped().items()))
        app._apply_human_move(station, rides[0])
    assert app._spotted(app.current_scene())
    app.draw((-1, -1))
    _click(app, _find_button(app.hud_panel.buttons, "reveal:3").rect.center)
    app.start_match(mode, Difficulty.EASY)
    assert not app._spotted_until


@pytest.mark.parametrize("size", [(1040, 680), (1920, 1080)])
def test_menu_help_and_details_fit_and_lead_everywhere(app, size) -> None:
    app.handle_event(pygame.event.Event(pygame.VIDEORESIZE, {"size": size, "w": size[0], "h": size[1]}))
    app.start_match(GameMode.HUMAN_DETECTIVES, Difficulty.EASY, 20, (4, 16, 31))
    _wait_for_ai_turns(app)
    window = pygame.Rect(0, 0, *size)
    offered = set()
    for name in ("options", "help", "details", "settings"):
        app._act(name)
        app.draw((-1, -1))
        assert all(window.contains(b.rect) for b in app.modal_buttons)
        offered |= {b.action_id for b in app.modal_buttons}
        _press(app, pygame.K_ESCAPE)
        assert app.modal is None
    assert {"details", "settings", "rules", "hint", "restart_game", "goto_menu", "zoom_in", "zoom_fit", "filter:BUS"} <= offered
    app._act("zoom_in")
    app.draw((-1, -1))
    _click(app, _find_button(app.hud_panel.buttons, "zoom_fit").rect.center)   # Show whole map.
    assert app.map_renderer.zoom == 1


def test_clicking_the_map_switches_detective_station_and_ticket(app) -> None:
    app.start_match(GameMode.HUMAN_DETECTIVES, Difficulty.EASY, 55, (4, 20, 31))
    _wait_for_ai_turns(app)
    state, at = app.controller.state, app.map_renderer.get_node_screen_pos
    app.draw((-1, -1))
    _click(app, at(20))   # Cobalt's station.
    assert state.current_player.id == "detective_2"
    app.draw((-1, -1))
    _click(app, at(19))
    assert app.selected_destination == 19 and state.detectives[1].position == 20
    _click(app, at(8))
    seen = [app.selected_transport]
    for _ in range(3):
        _click(app, at(8))
        seen.append(app.selected_transport)
    assert set(seen) == set(Transport) and seen[0] == seen[3]
    assert app.selected_destination == 8 and state.detectives[1].position == 20
    app.draw((-1, -1))
    _click(app, _find_button(app.hud_panel.buttons, "confirm_move").rect.center)
    assert state.detectives[1].position == 8 and state.current_player.id == "detective_1"
    app.draw((-1, -1))
    actions = {b.action_id for b in app.hud_panel.buttons}
    assert "detective:detective_3" in actions and "detective:detective_2" not in actions


def test_confirm_button_stays_in_sight_below_a_long_list(app) -> None:
    app.handle_event(pygame.event.Event(pygame.VIDEORESIZE, {"size": (1040, 680), "w": 1040, "h": 680}))
    app.start_match(GameMode.HUMAN_DETECTIVES, Difficulty.EASY, 55, (4, 16, 31))
    _wait_for_ai_turns(app)
    app._act("detective:detective_2")   # Station 16 has the longest list.
    app.draw((-1, -1))
    _click(app, app.map_renderer.get_node_screen_pos(8))
    app.draw((-1, -1))
    button = _find_button(app.hud_panel.buttons, "confirm_move")
    assert app.hud_panel.panel.contains(button.rect)
    _click(app, button.rect.center)
    assert app.controller.state.detectives[1].position == 8


def test_hiding_every_route_offers_a_way_back(app) -> None:
    app.start_match(GameMode.HUMAN_MR_X, Difficulty.EASY, 20, (4, 16, 31))
    for key in (pygame.K_1, pygame.K_2, pygame.K_3):
        _press(app, key)
    app.draw((-1, -1))
    assert not app.current_scene().legal
    _click(app, _find_button(app.hud_panel.buttons, "filter:ALL").rect.center)
    assert app.current_scene().legal


def test_hint_selects_a_legal_move_and_waits_for_the_player(app) -> None:
    app.start_match(GameMode.HUMAN_MR_X, Difficulty.EASY, 20, (4, 16, 31))
    app.draw((-1, -1))
    _click(app, _find_button(app.hud_panel.buttons, "help").rect.center)
    app.draw((-1, -1))
    _click(app, _find_button(app.modal_buttons, "hint").rect.center)
    app.draw((-1, -1))
    assert app.modal is None
    station, ride = app.selected_destination, app.selected_transport
    assert ride in app.controller.get_legal_moves_grouped()[station]
    assert app.controller.state.mr_x.position == 20 and app.advice
    _click(app, _find_button(app.hud_panel.buttons, "confirm_move").rect.center)
    assert app.controller.state.mr_x.position == station and not app.advice


def test_codebase_hygiene_no_pygame_in_logic_and_no_hardcoded_paths() -> None:
    """Core, engine, and AI modules must never import pygame or hardcode absolute paths."""
    project_root = Path(__file__).resolve().parents[1]
    for subdir in ("core", "engine", "ai"):
        for py_file in (project_root / "src" / subdir).glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            assert "import pygame" not in content, f"Forbidden pygame import in {py_file}"
            assert "from pygame" not in content, f"Forbidden pygame import in {py_file}"

    for py_file in (project_root / "src").rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert "/Users/" not in content, f"Hardcoded absolute path found in {py_file}"
        assert "C:\\" not in content, f"Hardcoded Windows path found in {py_file}"
