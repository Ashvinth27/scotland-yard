"""Pygame application: screens, input, settings and AI turns off the main thread."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from enum import Enum

import pygame

from src import presentation
from src.ai.decision_trace import AIDecisionTrace
from src.core.models import Difficulty, GameMode, Move, Transport
from src.engine.game_controller import GameController, MoveOutcome
from src.engine.game_state import PublicGameView
from src.ui import theme
from src.ui.dialogs import Dialog
from src.ui.hud_panel import HudPanel
from src.ui.map_renderer import MapRenderer
from src.ui.scene import Scene
from src.ui.widgets import Button, draw_text, icon, paragraph, wrap

REPLAY_STEP_MS = 800
TOAST_MS = 4500
SPOTTED_MS = 6000
QUICK_DELAY_MS = 90


class ScreenState(str, Enum):
    """Top-level UI screens."""

    MENU = "MENU"
    INSTRUCTIONS = "INSTRUCTIONS"
    PLAYING = "PLAYING"
    GAME_OVER = "GAME_OVER"


class ScotlandYardApp:
    """Pygame desktop application for Scotland Yard: New Veridian."""

    def __init__(self, controller: GameController | None = None, ai_step_delay_ms: int = 420,
                 headless: bool = False) -> None:
        if not pygame.get_init():
            pygame.init()
        self.controller = controller if controller is not None else GameController()
        self.recorder = presentation.MatchRecorder(self.controller)
        self.map_renderer = MapRenderer(self.controller.graph)
        self.hud_panel = HudPanel(self.controller.graph)

        self.window_size = (theme.DEFAULT_WINDOW_WIDTH, theme.DEFAULT_WINDOW_HEIGHT)
        if headless:
            self.screen = pygame.Surface(self.window_size)
        else:
            self.screen = pygame.display.set_mode(self.window_size, pygame.RESIZABLE)
            pygame.display.set_caption(theme.WINDOW_TITLE)
            pygame.key.set_repeat(350, 60)
        self.clock = pygame.time.Clock()
        self.running = True
        self.screen_state = ScreenState.MENU
        self._rules_return = ScreenState.MENU

        # Menu
        self.selected_mode = GameMode.HUMAN_DETECTIVES
        self.selected_difficulty = Difficulty.EASY
        self.resumable = False
        self._match_setup = (self.selected_mode, self.selected_difficulty)
        self.menu_buttons: list[Button] = []
        self.instructions_buttons: list[Button] = []
        self.gameover_buttons: list[Button] = []
        self.modal: str | None = None   # A box from src/ui/dialogs.py, or None.
        self.modal_buttons: list[Button] = []
        self._after_confirm = None
        self._city: tuple[tuple[int, int], pygame.Surface] | None = None

        # Match
        self.selected_destination: int | None = None
        self.selected_transport: Transport | None = None
        self.hidden_routes: set[Transport] = set()   # Kinds switched off in the panel.
        self.quick_move_mode = False
        self.hovered_node: int | None = None
        self.show_belief_overlay = True
        self.advice = ""             # Text of the hint on show.
        self.fast_ai = False
        self.focused_round: int | None = None
        self.coach: int | None = None
        self.replay_round = 0
        self.replay_playing = False
        self._replay_next_ms = 0
        self.focus: str | None = None    # Action id of the button the keyboard is on.
        self._keyboard = False
        self._drag: str | None = None    # "map" or "scrub"
        self.status_message = "Pick a highlighted station to move."
        self.status_is_error = False
        self._toast_until = 0
        self._spotted_until = 0   # A sighting is announced over the map until then.
        self._toast_button: Button | None = None

        # AI turns run on one worker; `_match_generation` cancels a stale match.
        self._ai_executor = ThreadPoolExecutor(max_workers=1)
        self._ai_future: Future[tuple[MoveOutcome, AIDecisionTrace]] | None = None
        self.ai_failed = False
        self._frozen_view: PublicGameView | None = None
        self._frozen_human_mr_x_pos: int | None = None
        self._frozen_scene: Scene | None = None
        self._scene: tuple[tuple, Scene] | None = None
        self._match_generation = 0
        self._ai_step_delay_ms = ai_step_delay_ms
        self._next_ai_trigger_ms = 0

    # ---------------------------------------------------------------- loop --
    def run(self) -> None:
        """Main Pygame event/update/render loop."""
        try:
            while self.running:
                for event in pygame.event.get():
                    self.handle_event(event)
                self.update()
                self.draw(pygame.mouse.get_pos())
                if pygame.display.get_surface() is not None:
                    pygame.display.flip()
                self.clock.tick(theme.FPS)
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Wait briefly for an active AI worker, then release Pygame."""
        self._cancel_pending_ai(timeout=2.0)
        self._ai_executor.shutdown(wait=False, cancel_futures=True)
        theme.clear_caches()
        if pygame.get_init():
            pygame.quit()

    # --------------------------------------------------------------- match --
    def start_match(self, mode: GameMode | None = None, difficulty: Difficulty | None = None,
                    mr_x_start: int | None = None, detective_starts: tuple[int, ...] | None = None,
                    rng_seed: int | None = None, tutorial: bool = False) -> None:
        """Start a fresh match and switch to the PLAYING screen."""
        self._cancel_pending_ai()
        if mode is not None:
            self.selected_mode = mode
        if difficulty is not None:
            self.selected_difficulty = difficulty
        self._match_setup = (self.selected_mode, self.selected_difficulty)
        self.map_renderer.reset_motion()
        self.map_renderer.fit()
        self.controller.start_new_game(mode=self.selected_mode, difficulty=self.selected_difficulty,
                                       mr_x_start=mr_x_start, detective_starts=detective_starts, rng_seed=rng_seed)
        self.recorder.start()
        self.screen_state = ScreenState.PLAYING
        self.modal = None
        self.hidden_routes.clear()
        self.selected_destination = self.selected_transport = None
        self.focused_round = None
        self._spotted_until = 0
        self.advice = ""
        self.coach = 0 if tutorial else None
        self.replay_playing = False
        self.resumable = False
        self.hud_panel.scroll = 0
        self.focus = None
        self._say("Pick a highlighted station to move.")
        if self.controller.state.is_game_over:
            self._finish()
        elif not self.controller.get_current_player().is_human:
            self._say("Your opponent is thinking.")
            self._schedule_ai()

    def _schedule_ai(self) -> None:
        delay = min(QUICK_DELAY_MS, self._ai_step_delay_ms) if self.fast_ai else self._ai_step_delay_ms
        self._next_ai_trigger_ms = pygame.time.get_ticks() + delay
        if delay and self._spotted_until:   # Leave time to read the sighting.
            self._next_ai_trigger_ms = max(self._next_ai_trigger_ms, self._spotted_until - (SPOTTED_MS - (1800 if self.fast_ai else 2600)))

    def _cancel_pending_ai(self, timeout: float = 5.0) -> None:
        """Invalidate the current match and drain any active AI worker."""
        self._match_generation += 1
        if self._ai_future is not None:
            self._ai_future.cancel()
            try:
                self._ai_future.result(timeout=timeout)
            except Exception:
                pass
            self._ai_future = None
        self._thaw()
        self.ai_failed = False

    def _thaw(self) -> None:
        self._frozen_view = self._frozen_human_mr_x_pos = self._frozen_scene = None

    def _finish(self) -> None:
        """The match has ended: show the result with the replay at its last round."""
        self.recorder.note()
        self.screen_state = ScreenState.GAME_OVER
        self.hidden_routes.clear()
        self.selected_destination = self.selected_transport = None
        self.focused_round = None
        self._spotted_until = 0
        self.coach = None
        self.hud_panel.scroll = 0
        self.focus = "play_again" if self._keyboard else None
        recap = self.recorder.recap()
        self.replay_round = len(recap["rounds"]) - 1 if recap else 0
        self.replay_playing = False
        self._say(recap["story"] if recap else self.controller.state.game_over_reason)

    def _say(self, message: str, error: bool = False, toast: bool = False) -> None:
        self.status_message, self.status_is_error = message, error
        self._toast_until = pygame.time.get_ticks() + TOAST_MS if error or toast else 0

    def _guard(self, then) -> None:
        """Ask before anything that throws away more than the opening round."""
        state = self.controller.state
        live = state is not None and not state.is_game_over and (self.resumable or self.screen_state == ScreenState.PLAYING)
        if live and state.round_num > 1:
            self._after_confirm = then
            self.modal, self.focus = "confirm", "modal_close"
        else:
            then()

    def lesson(self) -> str:
        """Tutorial text for this moment, or an empty string."""
        if self.coach is None or (self.coach < 3 and self._ai_future is not None):
            return ""
        return presentation.TUTORIAL[min(self.coach, 3)]

    # ------------------------------------------------------------ AI turns --
    def update(self) -> None:
        """Advance the replay or the AI turn without blocking rendering."""
        now = pygame.time.get_ticks()
        if self.screen_state == ScreenState.GAME_OVER and self.replay_playing and now >= self._replay_next_ms:
            self._show_round(self.replay_round + 1)
            self._replay_next_ms = now + REPLAY_STEP_MS
        if self.screen_state != ScreenState.PLAYING or self.controller.state is None:
            return
        if self._ai_future is not None:
            if not self._ai_future.done():
                return
            future, self._ai_future = self._ai_future, None
            self._thaw()
            try:
                outcome, trace = future.result()
            except Exception as exc:
                # Wait for the player. Retrying at once would fail forever.
                self.ai_failed = True
                self._say(f"Your opponent got stuck ({exc}). Nothing was lost.", error=True)
                return
            self._on_ai_turn_finished(outcome, trace)
            return
        if self.controller.state.is_game_over:
            self._finish()
            return
        if self.ai_failed or self.controller.get_current_player().is_human or now < self._next_ai_trigger_ms:
            return
        # Drawing uses this snapshot while the worker changes the live match.
        self._frozen_scene = self._live_scene()
        self._frozen_view = self._frozen_scene.view
        self._frozen_human_mr_x_pos = self._get_safe_human_mr_x_pos()
        self._ai_future = self._ai_executor.submit(self.controller.step_ai_turn)

    def _on_ai_turn_finished(self, outcome: MoveOutcome, trace: AIDecisionTrace) -> None:
        self.recorder.note()
        if outcome.is_game_over:
            self._finish()
            return
        ride = outcome.move.transport.value.lower()
        if outcome.revealed_position is not None:
            self._announce_sighting(outcome)
        elif trace.actor_id == "mr_x":
            self._say(f"Mr. X took a {ride}. Your turn.")
        else:
            self._say(f"{trace.actor_name} took the {ride} to {outcome.move.destination}.")
        if not self.controller.get_current_player().is_human:
            self._schedule_ai()

    def _announce_sighting(self, outcome: MoveOutcome) -> None:
        station = outcome.revealed_position
        self._say(f"Round {outcome.round_num}: Mr. X seen at {station}, {self.controller.graph.get_node(station).name}")
        self._spotted_until = pygame.time.get_ticks() + SPOTTED_MS
        self.map_renderer.fit()
        self.focused_round = outcome.round_num

    # --------------------------------------------------------------- scene --
    def _get_safe_human_mr_x_pos(self) -> int | None:
        """Mr. X's station, only for a human Mr. X or once the match has ended."""
        state = self.controller.state
        if state is None:
            return None
        if state.mode == GameMode.HUMAN_MR_X or state.is_game_over:
            return state.mr_x.position
        return None

    def _live_scene(self) -> Scene:
        """What may be shown now, rebuilt only after something changed."""
        state = self.controller.state
        key = (self._match_generation, id(state), state.round_num, state.active_player_idx, state.is_game_over,
               len(state.event_log), self._get_safe_human_mr_x_pos(), tuple(d.position for d in state.detectives))
        if self._scene is None or self._scene[0] != key:
            view = self.controller.get_public_view()
            human = not view.is_game_over and self.controller.get_current_player().is_human
            own = self._get_safe_human_mr_x_pos()
            self._scene = (key, Scene(
                view=view, mode=state.mode, difficulty=state.difficulty,
                mr_x_pos=own if own is not None else view.revealed_mr_x_position, human_turn=human,
                legal=self.controller.get_legal_moves_grouped() if human else {},
                switch=tuple(self.controller.get_switchable_detectives()),
                suspects=presentation.belief(view), clue=presentation.clue(view),
                tip=presentation.tip(view, state.mode == GameMode.HUMAN_MR_X),
                explain=presentation.explain(view.last_ai_trace, self.controller.graph), recap=self.recorder.recap()))
        return self._scene[1]

    def current_scene(self) -> Scene:
        """The scene to draw, without rides on hidden routes."""
        if self._ai_future is not None and self._frozen_scene is not None:
            return self._frozen_scene
        scene = self._live_scene()
        if not self.hidden_routes or not scene.legal:
            return scene
        kept = {n: left for n, rides in scene.legal.items() if (left := [t for t in rides if t not in self.hidden_routes])}
        return Scene(**{**scene.__dict__, "legal": kept})

    # --------------------------------------------------------------- input --
    def handle_event(self, event: pygame.event.Event) -> None:
        """Dispatch window, mouse and keyboard events."""
        if event.type == pygame.QUIT:
            self.running = False
        elif event.type == pygame.VIDEORESIZE:
            self.window_size = (max(theme.MIN_WINDOW_WIDTH, event.w), max(theme.MIN_WINDOW_HEIGHT, event.h))
            if pygame.display.get_surface() is not None:
                self.screen = pygame.display.set_mode(self.window_size, pygame.RESIZABLE)
            else:
                self.screen = pygame.Surface(self.window_size)
        elif event.type == pygame.MOUSEMOTION:
            if self._drag == "map":
                self.map_renderer.pan(*event.rel)
            elif self._drag == "scrub":
                self._scrub_to(event.pos[0])
            self.hovered_node = self.map_renderer.hit_test(event.pos) if self.screen_state == ScreenState.PLAYING else None
        elif event.type == pygame.KEYDOWN:
            self._handle_keydown(event.key, getattr(event, "mod", 0))
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self._keyboard, self.focus = False, None
            self._handle_left_click(event.pos)
        elif event.type == pygame.MOUSEBUTTONUP:
            self._drag = None
        elif event.type == pygame.MOUSEWHEEL and self.modal is None and self.screen_state in (ScreenState.PLAYING, ScreenState.GAME_OVER):
            pos = pygame.mouse.get_pos()
            if self.hud_panel.panel.collidepoint(pos):
                self.hud_panel.scroll_by(-event.y * 36)
            elif self.map_renderer.rect.collidepoint(pos):
                self.map_renderer.zoom_by(1.12 ** event.y, pos)

    def _choices(self) -> list[Button]:
        """The buttons the keyboard can reach now, in reading order."""
        if self.modal:
            found = self.modal_buttons
        elif self.screen_state == ScreenState.MENU:
            found = self.menu_buttons
        elif self.screen_state == ScreenState.INSTRUCTIONS:
            found = self.instructions_buttons
        else:
            found = self.hud_panel.buttons + ([self._toast_button] if self._toast_button else [])
        # Two buttons may share an action; the keyboard needs only the first.
        return list({b.action_id: b for b in reversed(found) if b.enabled}.values())[::-1]

    def _move_focus(self, step: int) -> None:
        self._keyboard = True
        choices = self._choices()
        if not choices:
            return
        ids = [b.action_id for b in choices]
        at = (ids.index(self.focus) + step) % len(ids) if self.focus in ids else (0 if step > 0 else -1)
        self.focus = ids[at]
        if choices[at].clip is not None and self.modal is None:
            self.hud_panel.reveal(choices[at].rect)

    def _handle_keydown(self, key: int, mod: int = 0) -> None:
        in_match = self.modal is None and self.screen_state in (ScreenState.PLAYING, ScreenState.GAME_OVER)
        if key == pygame.K_TAB:
            self._move_focus(-1 if mod & pygame.KMOD_SHIFT else 1)
            return
        if key == pygame.K_ESCAPE:
            self._escape()
            return
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self._keyboard = True
            if self.focus is not None and self.focus in [b.action_id for b in self._choices()]:
                self._act(self.focus)
            elif self.modal is None and self.screen_state == ScreenState.PLAYING and self.selected_transport is not None:
                self._act("confirm_move")
            elif self.modal is None and self.screen_state == ScreenState.MENU:
                self._act("play")
            return
        if in_match and self.screen_state == ScreenState.GAME_OVER and key in (pygame.K_LEFT, pygame.K_RIGHT):
            self.replay_playing = False
            self._show_round(self.replay_round + (1 if key == pygame.K_RIGHT else -1))
            return
        if key in (pygame.K_DOWN, pygame.K_RIGHT, pygame.K_UP, pygame.K_LEFT):
            self._move_focus(1 if key in (pygame.K_DOWN, pygame.K_RIGHT) else -1)
            return
        if not in_match:
            return
        always = {pygame.K_EQUALS: "zoom_in", pygame.K_PLUS: "zoom_in", pygame.K_KP_PLUS: "zoom_in", pygame.K_MINUS: "zoom_out",
                  pygame.K_KP_MINUS: "zoom_out", pygame.K_f: "zoom_fit", pygame.K_i: "details", pygame.K_r: "restart_game"}
        playing = {pygame.K_h: "hint", pygame.K_c: "toggle_quick_move", pygame.K_0: "filter:ALL", pygame.K_a: "filter:ALL",
                   pygame.K_1: "filter:TAXI", pygame.K_2: "filter:BUS", pygame.K_3: "filter:METRO",
                   pygame.K_b: "toggle_beliefs"}
        action = always.get(key) or (playing.get(key) if self.screen_state == ScreenState.PLAYING else None)
        if action:
            self._act(action)

    def _escape(self) -> None:
        if self.modal:
            self._act("modal_close")
        elif self.screen_state == ScreenState.INSTRUCTIONS:
            self._act("back_menu")
        elif self.focus is not None:
            self.focus = None
        elif self.screen_state == ScreenState.PLAYING:
            if self.selected_destination is not None:
                self._act("cancel_move")
            elif self.hidden_routes:
                self._act("filter:ALL")

    def _handle_left_click(self, pos: tuple[int, int]) -> None:
        if self.modal or self.screen_state in (ScreenState.MENU, ScreenState.INSTRUCTIONS):
            hit = next((b for b in self._choices() if b.contains(pos)), None)
            if hit:
                self._act(hit.action_id)
            return
        if self._toast_button and self._toast_button.contains(pos):
            self._act(self._toast_button.action_id)
            return
        action = self.hud_panel.handle_click(pos)
        if action is not None:
            self._act(action)
            return
        if self.hud_panel.scrub and self.hud_panel.scrub.collidepoint(pos):
            self._drag = "scrub"
            self._scrub_to(pos[0])
            return
        if not self.map_renderer.rect.collidepoint(pos):
            return
        if self.screen_state == ScreenState.PLAYING and self._ai_future is None and self.controller.get_current_player().is_human:
            action = self.map_renderer.handle_floating_click(pos)
            if action is not None:
                self._act(action)
                return
            station = self.map_renderer.hit_test(pos)
            if station is not None:
                self._handle_map_node_click(station)
                return
        self._drag = "map"

    def _scrub_to(self, x: int) -> None:
        recap, line = self._live_scene().recap, self.hud_panel.scrub
        if recap and line:
            self.replay_playing = False
            self._show_round(round((x - line.x - 10) / max(1, line.width - 20) * (len(recap["rounds"]) - 1)))

    def _show_round(self, number: int) -> None:
        recap = self._live_scene().recap
        last = len(recap["rounds"]) - 1 if recap else 0
        self.replay_round = max(0, min(last, number))
        if self.replay_round == last:
            self.replay_playing = False

    # ------------------------------------------------------------- actions --
    def _act(self, action: str) -> None:
        """One place for every button, key and map choice."""
        name, _, value = action.partition(":")
        if self.modal and name in ("rules", "hint", "reveal", "goto_menu", "zoom_in", "zoom_out", "zoom_fit"):
            self.modal = self.focus = None   # These show their result on the screen behind.
        if name == "mode":
            self.selected_mode = GameMode.HUMAN_MR_X if value == "mr_x" else GameMode.HUMAN_DETECTIVES
        elif name == "diff":
            self.selected_difficulty = Difficulty(value)
        elif name == "play":
            self._guard(self.start_match)
        elif name == "learn":
            self._guard(lambda: self.start_match(GameMode.HUMAN_DETECTIVES, Difficulty.EASY, tutorial=True))
        elif name == "resume":
            self.selected_mode, self.selected_difficulty = self._match_setup
            self.resumable = False
            self.screen_state, self.focus = ScreenState.PLAYING, None
            self._schedule_ai()
        elif name in ("instructions", "rules"):
            self._rules_return = self.screen_state
            self.screen_state, self.focus = ScreenState.INSTRUCTIONS, None
        elif name == "back_menu":
            self.screen_state, self.focus = self._rules_return, None
        elif name == "quit":
            self.running = False
        elif name in ("settings", "options", "help", "details"):
            self.modal, self.focus = name, None
        elif name == "modal_close":
            self.modal = self.focus = None
        elif name == "confirm_leave":
            self.modal = self.focus = None
            self._after_confirm()
        elif name == "set":
            self._toggle_setting(value)
        elif name == "restart_game":
            self._guard(self._restart)
        elif name == "play_again":
            self._restart()
        elif name == "switch_sides":
            other = GameMode.HUMAN_DETECTIVES if self._match_setup[0] == GameMode.HUMAN_MR_X else GameMode.HUMAN_MR_X
            self.start_match(other, self._match_setup[1])
        elif name == "goto_menu":
            state = self.controller.state
            # Let a running AI turn land first, so the match can be resumed.
            if self._ai_future is not None:
                try:
                    self._ai_future.result(timeout=5.0)
                except Exception:
                    pass
                self.update()
            self.resumable = state is not None and not state.is_game_over
            self.screen_state, self.focus, self.coach = ScreenState.MENU, None, None
        elif name == "retry_ai":
            self.ai_failed = False
            self._say("Trying again.")
            self._next_ai_trigger_ms = 0
        elif name == "hint":
            self._show_hint()
        elif name == "coach_done":
            self.coach = None
        elif name == "filter":
            self._toggle_route(None if value == "ALL" else Transport(value))
        elif name == "detective":
            self._switch_detective(value)
        elif name == "quick_move":
            station, _, ride = value.partition(":")
            self._choose(int(station), Transport(ride))
        elif name in ("pick_transport", "transport"):
            if self.selected_destination is not None:
                self._choose(self.selected_destination, Transport(value))
        elif name == "confirm_move":
            if self.selected_destination is not None and self.selected_transport is not None:
                self._apply_human_move(self.selected_destination, self.selected_transport)
        elif name == "cancel_move":
            self.advice = ""
            self.selected_destination = self.selected_transport = None
            self._say("Selection cleared.")
        elif name == "toggle_quick_move":
            self._toggle_setting("oneClick")
            self._say(f"One-click travel is {'on' if self.quick_move_mode else 'off'}.", toast=True)
        elif name == "toggle_beliefs":
            self._toggle_setting("suspects")
        elif name == "reveal":
            self._look_at_sighting(int(value))
        elif name == "replay":
            if not self.replay_playing and self.replay_round == len(self._live_scene().recap["rounds"]) - 1:
                self.replay_round = 0
            self.replay_playing = not self.replay_playing
            self._replay_next_ms = pygame.time.get_ticks() + REPLAY_STEP_MS
        elif name == "zoom_in":
            self.map_renderer.zoom_by(1.35)
        elif name == "zoom_out":
            self.map_renderer.zoom_by(1 / 1.35)
        elif name == "zoom_fit":
            self.map_renderer.fit()

    def _show_hint(self) -> None:
        """Suggest a move and select it, leaving the decision to the player."""
        if self._ai_future is not None or self.screen_state != ScreenState.PLAYING or not self.controller.get_current_player().is_human:
            return
        found = presentation.hint(self.controller)
        self.selected_destination, self.selected_transport = found["station"], Transport(found["transport"])
        self.hidden_routes.discard(self.selected_transport)
        self.advice = found["text"]
        self._say(self.advice)
        if self._keyboard:
            self.focus = "confirm_move"

    def _restart(self) -> None:
        self.start_match(*self._match_setup)

    _SETTINGS = {"oneClick": "quick_move_mode", "suspects": "show_belief_overlay",
                 "fastAi": "fast_ai", "calm": "calm"}

    @property
    def calm(self) -> bool:
        return self.map_renderer.calm

    @calm.setter
    def calm(self, on: bool) -> None:
        self.map_renderer.calm = on

    def _toggle_setting(self, name: str) -> None:
        field = self._SETTINGS[name]
        setattr(self, field, not getattr(self, field))
        if name == "oneClick":
            self.selected_destination = self.selected_transport = None
            self.advice = ""

    def _toggle_route(self, transport: Transport | None) -> None:
        """Hide or show one kind of route, or show everything."""
        if transport is None:
            self.hidden_routes.clear()
        else:
            self.hidden_routes ^= {transport}
        self.selected_destination = self.selected_transport = None
        self.advice = ""
        self._say("Showing all routes." if transport is None else
                  f"{transport.value.title()} routes {'hidden' if transport in self.hidden_routes else 'shown'}.")

    def _switch_detective(self, player_id: str) -> None:
        if self._ai_future is not None or player_id not in self.controller.get_switchable_detectives():
            return
        self.controller.select_detective(player_id)
        self.selected_destination = self.selected_transport = None
        self.advice = ""
        self._say(f"{self.controller.get_current_player().name}, pick a station.")

    def _look_at_sighting(self, round_: int) -> None:
        station = dict(self._live_scene().view.reveal_history if self._ai_future is None else self._frozen_view.reveal_history).get(round_)
        if station is None:
            return
        if self.screen_state == ScreenState.GAME_OVER:
            self.replay_playing = False
            self._show_round(round_)
            self.map_renderer.focus(station)
        elif self.focused_round == round_:
            self.focused_round = None
            self.map_renderer.fit()
        else:
            self.focused_round = round_
            self.map_renderer.focus(station)

    def _choose(self, station: int, ride: Transport) -> None:
        if self._ai_future is not None:
            return
        if self.quick_move_mode:
            self._apply_human_move(station, ride)
            return
        self.advice = ""
        self.selected_destination, self.selected_transport = station, ride
        self._say(f"{ride.value.title()} to {station} selected.")
        if self._keyboard:
            self.focus = "confirm_move"

    def _handle_map_node_click(self, node_id: int) -> None:
        self.advice = ""
        player = self.controller.get_current_player()
        other = next((d.id for d in self.controller.state.detectives if d.position == node_id), None)
        if other in self.controller.get_switchable_detectives():
            self._switch_detective(other)
            return
        rides = self.current_scene().legal.get(node_id)
        name = self.controller.graph.get_node(node_id).name
        if rides:
            if len(rides) == 1 and self.quick_move_mode:
                self._apply_human_move(node_id, rides[0])
                return
            # Clicking the chosen station again moves on to its next ticket.
            again = self.selected_destination == node_id and self.selected_transport in rides
            ride = rides[(rides.index(self.selected_transport) + 1) % len(rides)] if again else rides[0]
            self.selected_destination, self.selected_transport = node_id, ride
            self._say(f"{ride.value.title()} to {node_id}, {name}, selected.")
            return
        self.selected_destination = self.selected_transport = None
        if node_id == player.position:
            self._say(f"{player.name} is at {node_id}, {name}.", toast=True)
            return
        kinds = self.controller.graph.get_available_transports(player.position, node_id)
        who = "You" if player.id == "mr_x" else presentation.short_name(player.name)
        if node_id in self.controller.get_legal_moves_grouped():
            why = f"The ride to {node_id} is on a hidden route. Show that route to travel there."
        elif any(d.position == node_id for d in self.controller.get_public_view().detectives):
            why = f"A detective is already at {node_id}."
        elif kinds:
            why = f"{who} {'have' if who == 'You' else 'has'} no {' or '.join(k.value.lower() for k in kinds)} ticket left for {node_id}."
        else:
            why = f"No direct ride from {player.position} to {node_id}."
        self._say(why, error=True)

    def _apply_human_move(self, destination: int, transport: Transport) -> None:
        if self._ai_future is not None or not self.controller.get_current_player().is_human:
            return
        player = self.controller.get_current_player()
        ok, outcome, error = self.controller.try_apply_move(Move(player_id=player.id, destination=destination, transport=transport))
        if not ok:
            self._say(f"That move isn't allowed. {error}", error=True)
            return
        self.recorder.note()
        self.selected_destination = self.selected_transport = None
        self.advice = ""
        self.hud_panel.scroll = 0
        if self.coach is not None:
            self.coach += 1
        if outcome.is_game_over:
            self._finish()
            return
        following = self.controller.get_current_player()
        if outcome.revealed_position is not None:
            self._announce_sighting(outcome)
        elif outcome.skipped_detectives:
            self._say(f"No legal move for {', '.join(outcome.skipped_detectives)}, so that turn is skipped.", toast=True)
        else:
            self._say(f"{following.name}, pick a station." if following.is_human else "Your opponent is thinking.")
        if not following.is_human:
            self._schedule_ai()

    # ------------------------------------------------------------- drawing --
    def draw(self, mouse_pos: tuple[int, int] | None = None) -> None:
        """Render the current screen onto `self.screen`."""
        mouse_pos = pygame.mouse.get_pos() if mouse_pos is None else mouse_pos
        self.window_size = self.screen.get_size()   # The OS may clamp the window.
        self.screen.fill(theme.NIGHT)
        below = (-1, -1) if self.modal else mouse_pos
        if self.screen_state == ScreenState.MENU:
            self._draw_menu(below)
        elif self.screen_state == ScreenState.INSTRUCTIONS:
            self._draw_instructions(below)
        else:
            self._draw_match(below)
        if self.modal:
            self.modal_buttons = Dialog(self, mouse_pos).draw()
        self._draw_focus()

    def _draw_match(self, mouse_pos: tuple[int, int]) -> None:
        scene = self.current_scene()
        over = scene.view.is_game_over
        area = self.hud_panel.layout(self.window_size, over)
        self.hud_panel.draw(self.screen, self, scene, mouse_pos)
        self.gameover_buttons = [b for b in self.hud_panel.buttons if b.action_id in (
            "play_again", "switch_sides", "goto_menu", "replay")] if over else []
        pointed = next((b.action_id for b in self.hud_panel.buttons if b.hovered or b.action_id == self.focus), "")
        preview = int(pointed.split(":")[1]) if pointed.startswith("quick_move:") else None
        self.map_renderer.draw(
            self.screen, area, scene, selected=self.selected_destination, transport=self.selected_transport,
            hidden=frozenset(self.hidden_routes), suspects=self.show_belief_overlay, preview=preview,
            focused_round=self.focused_round, replay=self.replay_round if over else None,
            picker=self.quick_move_mode, mouse_pos=mouse_pos, ping=self._spotted(scene))
        if self.map_renderer.zoom > 1:
            self.hud_panel.draw_whole_map(self.screen, area)
        if self._spotted(scene):
            self._draw_spotted(area, scene)
        self._draw_toast(area, mouse_pos)

    def _spotted(self, scene: Scene) -> bool:
        view = scene.view   # Gone once the next round starts.
        return (bool(view.reveal_history) and view.reveal_history[-1][0] == view.round_num and not view.is_game_over
                and pygame.time.get_ticks() < self._spotted_until)

    def _draw_spotted(self, area: pygame.Rect, scene: Scene) -> None:
        """Mr. X surfaces: a large message, kept clear of the station itself."""
        news = presentation.sighting(scene.view, self.controller.graph, scene.as_mr_x)
        lines = wrap(news["text"], 17, "bold", area.width - 140)
        width = max(theme.font(34, "title").size(news["title"])[0], *(theme.font(17, "bold").size(t)[0] for t in lines)) + 100
        box = pygame.Rect(0, 0, width, 62 + 23 * len(lines))
        if self.map_renderer.get_node_screen_pos(news["station"])[1] < area.y + area.height * .4:
            box.midbottom = (area.centerx, area.bottom - 18)
        else:
            box.midtop = (area.centerx, area.y + 14)
        pygame.draw.rect(self.screen, theme.UNDER, box.move(0, 6), border_radius=6)
        pygame.draw.rect(self.screen, theme.ALERT if scene.as_mr_x else theme.TICKET, box, border_radius=6)
        eye = icon("eye", 42, theme.NIGHT)
        self.screen.blit(eye, eye.get_rect(midleft=(box.x + 18, box.centery)))
        draw_text(self.screen, news["title"], 34, theme.NIGHT, (box.x + 76, box.y + 8), "title")
        for i, words in enumerate(lines):
            draw_text(self.screen, words, 17, theme.NIGHT, (box.x + 76, box.y + 49 + 23 * i), "bold")

    def _draw_toast(self, area: pygame.Rect, mouse_pos: tuple[int, int]) -> None:
        self._toast_button = None
        if self.screen_state != ScreenState.PLAYING or not (self.ai_failed or pygame.time.get_ticks() < self._toast_until):
            return
        extra = 112 if self.ai_failed else 0
        lines = wrap(self.status_message, 16, "bold", min(560, area.width - 60 - extra))
        width = max(theme.font(16, "bold").size(line)[0] for line in lines) + 32 + extra
        box = pygame.Rect(0, 0, width, max(20 + 22 * len(lines), 56 if extra else 0))
        box.midbottom = (area.centerx, area.bottom - 14)
        pygame.draw.rect(self.screen, theme.UNDER, box.move(0, 4), border_radius=4)
        pygame.draw.rect(self.screen, theme.PANEL, box, border_radius=4)
        pygame.draw.rect(self.screen, theme.ALERT if self.status_is_error else theme.HAZE, box, 1, border_radius=4)
        y = box.centery - 11 * len(lines)
        for i, line in enumerate(lines):
            draw_text(self.screen, line, 16, theme.TICKET, (box.x + 16, y + 22 * i + 1), "bold")
        if self.ai_failed:
            self._toast_button = Button(pygame.Rect(box.right - 112, box.centery - 20, 98, 38), "Try again", "retry_ai", "main")
            self._toast_button.draw(self.screen, mouse_pos)

    def _draw_focus(self) -> None:
        """A ring around the keyboard's button, which stays put between turns."""
        if not self._keyboard:
            return
        choices = self._choices()
        spot = next((b for b in choices if b.action_id == self.focus), None)
        if spot is None:
            if self.focus is None or self.screen_state != ScreenState.PLAYING or self.modal:
                return
            spot = next((b for b in choices if b.action_id.startswith("quick_move:")), None)
            if spot is None:
                return
            self.focus = spot.action_id
        if spot.clip is not None:
            self.screen.set_clip(spot.clip)
        paper = spot.clip is not None and self.screen_state == ScreenState.GAME_OVER and self.modal is None
        pygame.draw.rect(self.screen, theme.SUSPICION if not paper else theme.INK_SOFT, spot.rect.inflate(10, 10), 3, border_radius=7)
        self.screen.set_clip(None)

    def _button(self, group: list[Button], rect: pygame.Rect, label: str, action: str, mouse_pos, **more) -> None:
        button = Button(rect, label, action, **more)
        button.draw(self.screen, mouse_pos)
        group.append(button)

    def _draw_menu(self, mouse_pos: tuple[int, int]) -> None:
        self.menu_buttons = group = []
        w, h = self.window_size
        side_w = min(600, max(500, round(w * .42)))
        self._draw_city(pygame.Rect(side_w, 0, w - side_w, h))
        pygame.draw.line(self.screen, theme.RAIL, (side_w, 0), (side_w, h))
        x, inner = 48, side_w - 96
        big = h >= 780
        size, line = (100, 84) if big else (76, 64)
        y = max(18, (h - (742 if big else 640)) // 2)
        for word in ("Scotland", "Yard"):
            draw_text(self.screen, word, size, theme.TICKET, (x - 3, y - round(size * .16)), "title")
            y += line
        y = paragraph(self.screen, presentation.INTRO, 19 if big else 16, theme.HAZE, (x, y + 14), inner) + (18 if big else 10)
        draw_text(self.screen, "Play as", 20, theme.TICKET, (x, y), "sign")
        y += 30
        half, tall = (inner - 10) // 2, 118 if big else 106
        for i, (mode, (label, note)) in enumerate(presentation.SIDES.items()):
            self._button(group, pygame.Rect(x + i * (half + 10), y, half, tall), label,
                         "mode:mr_x" if mode == "HUMAN_MR_X" else "mode:detectives", mouse_pos, style="side", detail=note,
                         selected=self.selected_mode.value == mode)
        y += tall + (22 if big else 15)
        draw_text(self.screen, "Difficulty", 20, theme.TICKET, (x, y), "sign")
        y += 30
        third = (inner - 16) // 3
        for i, level in enumerate(Difficulty):
            self._button(group, pygame.Rect(x + i * (third + 8), y, third, 42), level.value.title(), f"diff:{level.value}",
                         mouse_pos, selected=self.selected_difficulty == level)
        y = paragraph(self.screen, presentation.DIFFICULTIES[self.selected_difficulty.value], 15, theme.HAZE, (x, y + 54), inner) + 14
        self._button(group, pygame.Rect(x, y, inner, 56), "Start the chase", "play", mouse_pos, style="main", size=26)
        y += 74
        extras = [("Learn in 3 moves", "learn"), ("Rules", "instructions"), ("Settings", "settings"), ("Quit", "quit")]
        if self.resumable:
            extras.insert(0, (f"Resume round {self.controller.state.round_num}", "resume"))
        widths = [theme.font(15, "bold").size(label)[0] for label, _ in extras]
        pad = min(28, (inner - 8 * (len(extras) - 1) - sum(widths)) // len(extras))
        at = x
        for (label, action), width in zip(extras, widths):
            self._button(group, pygame.Rect(at, y, width + pad, 42), label, action, mouse_pos)
            at += width + pad + 8

    def _draw_city(self, area: pygame.Rect) -> None:
        if self._city is None or self._city[0] != area.size:
            art = pygame.image.load(str(presentation.ASSETS / "city.jpg"))
            k = max(area.width / art.get_width(), area.height / art.get_height())
            seen = pygame.Rect(0, 0, round(area.width / k), round(area.height / k))
            seen.topleft = (round((art.get_width() - seen.width) * .35), round((art.get_height() - seen.height) * .6))
            seen.clamp_ip(art.get_rect())
            self._city = (area.size, pygame.transform.smoothscale(art.subsurface(seen), area.size))
        self.screen.blit(self._city[1], area)

    def _draw_instructions(self, mouse_pos: tuple[int, int]) -> None:
        self.instructions_buttons = []
        w, h = self.window_size
        width = min(860, w - 80)
        x = (w - width) // 2
        y = max(16, (h - 648) // 2)
        draw_text(self.screen, "How to play", 44, theme.TICKET, (x, y), "title")
        y += 62
        for heading, body in presentation.RULES:
            pygame.draw.line(self.screen, theme.RAIL, (x, y), (x + width, y))
            draw_text(self.screen, heading, 21, theme.TICKET, (x, y + 12), "sign")
            end = paragraph(self.screen, body, 17, theme.HAZE, (x + 170, y + 12), width - 170)
            if heading == "Tickets":
                at = x + 170
                for kind in Transport:
                    self.screen.blit(icon(kind, 22), (at, end + 5))
                    at = draw_text(self.screen, kind.value.title(), 16, theme.TICKET, (at + 30, end + 6), "bold").right + 22
                end += 32
            y = max(end, y + 40) + 13
        pygame.draw.line(self.screen, theme.RAIL, (x, y), (x + width, y))
        draw_text(self.screen, "Keyboard", 21, theme.TICKET, (x, y + 12), "sign")
        keys = (("Tab", "or arrows to move"), ("Enter", "choose"), ("Esc", "cancel"), ("H", "suggest a move"),
                ("I", "match details"), ("C", "one-click"), ("R", "restart"), ("+  −  F", "zoom and fit"), ("1 2 3", "hide taxi, bus, metro"), ("0", "show all"), ("B", "suspects"))
        at, row = x + 170, y + 12
        for key, what in keys:
            size = theme.font(15, "bold").size(key)[0] + 16
            if at + size + theme.font(15).size(what)[0] + 8 > x + width:
                at, row = x + 170, row + 34
            box = pygame.Rect(at, row, size, 26)
            pygame.draw.rect(self.screen, theme.RAISED, box, border_radius=4)
            pygame.draw.rect(self.screen, theme.RAIL, box, 1, border_radius=4)
            draw_text(self.screen, key, 15, theme.TICKET, box.center, "bold", "center")
            at = draw_text(self.screen, what, 15, theme.HAZE, (box.right + 8, row + 4)).right + 20
        y = min(row + 48, h - 62)
        back = "Main menu" if self._rules_return == ScreenState.MENU else "Back to the match"
        self._button(self.instructions_buttons, pygame.Rect(x, y, 190, 44), back, "back_menu", mouse_pos, style="main", size=16)
        if self._rules_return == ScreenState.MENU:
            self._button(self.instructions_buttons, pygame.Rect(x + 202, y, 170, 44), "Learn in 3 moves", "learn", mouse_pos)
