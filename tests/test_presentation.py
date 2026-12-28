"""The shared look and wording: consistency, readability, secrecy and the replay."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest

from src import config, presentation
from src.core.models import Difficulty, GameMode, Transport
from src.engine.game_controller import GameController

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
JS = (ROOT / "web" / "app.js").read_text(encoding="utf-8")


def _luminance(name: str) -> float:
    parts = [v / 255 for v in presentation.rgb(name)]
    parts = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in parts]
    return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + .05) / (low + .05)


def test_both_versions_share_colours_fonts_and_settings() -> None:
    from src.ui import theme
    from src.ui.app import ScotlandYardApp

    for transport in Transport:
        name = transport.value.lower()
        assert theme.TRANSPORT[transport] == config.TRANSPORT_COLORS[transport.value] == presentation.rgb(name)
        assert f"var(--{name})" in CSS
    # Every colour variable the page uses comes from the shared palette.
    local = set(re.findall(r"--([\w-]+):", CSS))
    assert set(re.findall(r"var\(--([\w-]+)\)", CSS)) - local <= set(presentation.PALETTE)
    faces = set(re.findall(r"/fonts/([\w-]+)\.ttf", CSS))
    assert set(theme._FACES.values()) <= faces
    assert all((presentation.ASSETS / "fonts" / f"{face}.ttf").is_file() for face in faces)
    keys = {key for key, *_ in presentation.SETTINGS}
    assert set(ScotlandYardApp._SETTINGS) == keys
    assert all(f"settings.{key}" in JS for key in keys)


def test_text_is_large_and_clear_enough() -> None:
    for ink, paper in (("ticket", "night"), ("ticket", "raised"), ("haze", "panel"), ("haze", "raised"),
                       ("night", "ticket"), ("ink-soft", "ticket"), ("night", "suspicion"),
                       ("#FFFFFF", "detective-1"), ("night", "detective-2"), ("night", "detective-3")):
        assert _contrast(ink, paper) >= 4.5, (ink, paper)
    sizes = [float(s) for s in re.findall(r"(?:font-size:|font:[^;}]*?)(\d+(?:\.\d+)?)px", CSS)]
    # Station numbers are map artwork; they grow with the map and the zoom.
    assert sorted(set(s for s in sizes if s < 14)) == [11.8]


@pytest.mark.parametrize("mode", list(GameMode))
@pytest.mark.parametrize("difficulty", [Difficulty.EASY, Difficulty.MEDIUM])
def test_recap_stays_locked_until_the_end_and_then_tells_the_truth(mode, difficulty) -> None:
    controller, rng = GameController(), random.Random(7)
    recorder = presentation.MatchRecorder(controller)
    controller.start_new_game(mode, difficulty, rng_seed=7)
    recorder.start()
    path = [controller.state.mr_x.position]
    while not controller.state.is_game_over:
        assert recorder.recap() is None
        if controller.get_current_player().is_human:
            controller.apply_move(rng.choice(controller.get_legal_moves_for_current_player()))
        else:
            controller.step_ai_turn()
        recorder.note()
        if len(controller.state.mr_x_log) == len(path):
            path.append(controller.state.mr_x.position)
    recap = recorder.recap()
    assert [f["x"] for f in recap["rounds"]] == path
    seen = dict(controller.state.reveal_history)
    assert all(recap["rounds"][r]["x"] == station for r, station in seen.items())
    for a, b in zip(recap["rounds"], recap["rounds"][1:]):
        assert Transport(b["transport"]) in controller.graph.get_available_transports(a["x"], b["x"])
    json.dumps(recap)
    controller.start_new_game(mode, difficulty, rng_seed=8)
    assert recorder.recap() is None   # A new match locks the story again.


def test_live_wording_uses_public_facts_only() -> None:
    controller = GameController()
    controller.start_new_game(GameMode.HUMAN_DETECTIVES, Difficulty.HARD, mr_x_start=20, detective_starts=(4, 16, 31))
    controller.step_ai_turn()

    def told() -> str:
        view = controller.get_public_view()
        return json.dumps([presentation.clue(view), presentation.belief(view), [presentation.tidy(e) for e in view.event_log],
                           presentation.explain(view.last_ai_trace, controller.graph)])
    before = told()
    controller.state.mr_x.position = 57
    assert told() == before


def test_ai_reasons_name_the_move_that_was_made() -> None:
    controller = GameController()
    for difficulty in Difficulty:
        controller.start_new_game(GameMode.HUMAN_MR_X, difficulty, mr_x_start=20, detective_starts=(4, 16, 31))
        controller.apply_move(controller.get_legal_moves_for_current_player()[0])
        _, trace = controller.step_ai_turn()
        told = presentation.explain(trace, controller.graph)
        assert told["title"].endswith(f"to {trace.chosen_move.destination}")
        assert told["options"][0]["station"] == trace.chosen_move.destination
        assert all(.15 <= presentation.bar_fraction(o["score"], told["options"]) <= 1 for o in told["options"])


@pytest.mark.parametrize("mode", list(GameMode))
def test_hints_are_legal_change_nothing_and_never_leak(mode) -> None:
    controller, rng = GameController(), random.Random(3)
    controller.start_new_game(mode, Difficulty.HARD, rng_seed=3)
    checked = 0
    while not controller.state.is_game_over:
        state = controller.state
        if not state.current_player.is_human:
            with pytest.raises(ValueError):
                presentation.hint(controller)
            controller.step_ai_turn()
            continue
        before = (len(state.event_log), len(state.ai_trace_history), state.last_ai_trace, state.difficulty, state.round_num)
        told = presentation.hint(controller)
        assert Transport(told["transport"]) in controller.get_legal_moves_grouped()[told["station"]]
        assert before == (len(state.event_log), len(state.ai_trace_history), state.last_ai_trace, state.difficulty, state.round_num)
        view = controller.get_public_view()
        if mode == GameMode.HUMAN_DETECTIVES and view.revealed_mr_x_position is None:
            real, tip = state.mr_x.position, presentation.tip(view, False)
            for fake in (1, 30, 57):
                state.mr_x.position = fake
                assert presentation.hint(controller) == told
                assert presentation.tip(controller.get_public_view(), False) == tip
            state.mr_x.position = real
        checked += 1
        controller.apply_move(rng.choice(controller.get_legal_moves_for_current_player()))
    assert checked


def test_next_reveal_matches_the_reveal_rounds() -> None:
    controller = GameController()
    controller.start_new_game(GameMode.HUMAN_MR_X, Difficulty.EASY, rng_seed=1)
    told = {}
    for number in range(1, 21):
        controller.state.round_num = number
        told[number] = presentation.next_reveal(controller.get_public_view())
    assert told[1] == told[2] == "Next reveal: round 3" and told[3] == "Mr. X is revealed this round"
    assert told[18] == "Next reveal: round 19" and told[20] == "No reveals left"


def test_only_mr_x_is_warned_and_only_before_a_reveal() -> None:
    controller = GameController()
    controller.start_new_game(GameMode.HUMAN_MR_X, Difficulty.EASY, rng_seed=1)
    warned = []
    for number in range(1, 21):
        controller.state.round_num = number
        view = controller.get_public_view()
        assert presentation.sighting(view, controller.graph, True) is None
        assert not presentation.warning(view, False)
        if presentation.warning(view, True):
            warned.append(number)
    assert warned == [3, 7, 11, 15, 19]
    controller.state.reveal_history.append((3, 20))
    told = presentation.sighting(controller.get_public_view(), controller.graph, False)
    assert told["title"] == "Mr. X spotted!" and told["last"] == "Last seen at 20 in round 3"
