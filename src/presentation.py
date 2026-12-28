"""Look and wording shared by the browser and Pygame versions.

Both interfaces take their colours, texts and match summaries from here, so they
cannot drift apart. Nothing in this module imports Pygame or changes the game.

Information security: every helper takes `PublicGameView`. The one exception is
`MatchRecorder`, which remembers full positions for the replay and refuses to
hand them out until the match is over.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from src import config
from src.ai.decision_trace import AIDecisionTrace
from src.core.graph import CityGraph
from src.core.models import Difficulty, Role, Transport
from src.engine.game_controller import GameController
from src.engine.game_state import PublicGameView

ASSETS = Path(__file__).resolve().parents[1] / "assets"

# --------------------------------------------------------------------------
# Night Network palette. Cream ("ticket") always means a choice or a known fact.
# --------------------------------------------------------------------------
PALETTE: dict[str, str] = {
    "night": "#10131A", "panel": "#1A1F29", "raised": "#252B37", "rail": "#39424F",
    "haze": "#AEB6C4", "ticket": "#F3F0E8", "ticket-edge": "#A19E93", "under": "#0A0D12",
    "ink-soft": "#4A5160",
    "taxi": "#F4C542", "bus": "#35C2B4", "metro": "#F2553D",
    "taxi-dim": "#6F5F33", "bus-dim": "#2C6361", "metro-dim": "#7C4038",
    "detective-1": "#C9305E", "detective-2": "#5B9BFF", "detective-3": "#F08A24",
    "mr-x": "#10131A", "suspicion": "#A98BFF", "alert": "#FFB4A6",
}
# Text colour that stays readable on each player's piece.
ON_PLAYER = {"mr_x": "#F3F0E8", "detective_1": "#FFFFFF", "detective_2": "#10131A", "detective_3": "#10131A"}


def rgb(name: str) -> tuple[int, int, int]:
    """Palette entry (or #hex) as the RGB tuple Pygame expects."""
    value = PALETTE.get(name, name).lstrip("#")
    return int(value[:2], 16), int(value[2:4], 16), int(value[4:], 16)


def css_variables() -> str:
    return ":root{" + "".join(f"--{k}:{v};" for k, v in PALETTE.items()) + "}\n"


# --------------------------------------------------------------------------
# Fixed texts
# --------------------------------------------------------------------------
SIDES = {
    "HUMAN_DETECTIVES": ("Detectives", "Work out where Mr. X is and close in."),
    "HUMAN_MR_X": ("Mr. X", "Stay hidden until round 20."),
}
DIFFICULTIES = {
    "EASY": "Easy opponents think one move ahead.",
    "MEDIUM": "Medium opponents weigh distance, tickets and escape routes.",
    "HARD": "Hard opponents search several moves ahead.",
}
INTRO = "Mr. X is somewhere on the night network. Twenty rounds, three detectives, five sightings."
_REVEALS = ", ".join(map(str, config.REVEAL_ROUNDS[:-1])) + f" and {config.REVEAL_ROUNDS[-1]}"
RULES = (
    ("Goal", "Detectives win by landing on Mr. X, or by leaving Mr. X with no legal move. "
             f"Mr. X wins by lasting {config.MAX_ROUNDS} rounds, or if no detective can move."),
    ("Each round", "Mr. X moves first, then each detective once, in any order. Two detectives can't share "
                   "a station, and Mr. X can't move onto a detective."),
    ("Tickets", "Every move uses one ticket and tickets never come back. Taxis make short hops, "
                "buses link hubs, and the metro crosses the city."),
    ("Sightings", "Everyone sees which ticket Mr. X uses. The station itself is only shown in "
                  f"rounds {_REVEALS}."),
)
TUTORIAL = (
    "Move 1 of 3. Cream rings mark the stations you can reach. Pick one, then press Confirm Move.",
    "Move 2 of 3. Rides cost tickets, listed under Tickets left. Click another detective to move them first.",
    "Move 3 of 3. Violet rings show where Mr. X could be. The row under the map shows the tickets Mr. X has used.",
    "You know the basics. Mr. X surfaces in round 3, so close in before then.",
)
HELP = {   # What the Help button says while you play each side.
    "HUMAN_DETECTIVES": (
        "Pick a ringed station on the map, or press a button beside it.",
        "Press Confirm Move. Your three detectives each move once per round.",
        f"Land on Mr. X before round {config.MAX_ROUNDS} ends to win."),
    "HUMAN_MR_X": (
        "Pick a ringed station on the map, or press a button beside it.",
        "Press Confirm Move. The three detectives then move one at a time.",
        f"Stay away from them until round {config.MAX_ROUNDS} ends to win."),
}
SETTINGS = (
    ("oneClick", "One-click travel", "Move as soon as you pick a station, without confirming.", False),
    ("suspects", "Show suspects", "Ring the stations where Mr. X could be.", True),
    ("fastAi", "Quick opponents", "Shorten the pause before each AI move.", False),
    ("calm", "Reduce motion", "Turn off glides and pulses.", False),
)


def content() -> dict:
    """The fixed texts, in the form the browser downloads."""
    return {"sides": SIDES, "difficulties": DIFFICULTIES, "intro": INTRO, "rules": RULES,
            "tutorial": TUTORIAL, "help": HELP, "settings": SETTINGS}


# --------------------------------------------------------------------------
# Live match texts
# --------------------------------------------------------------------------
_NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
MAX_RINGS = 25   # More suspects than this say nothing, so they are not drawn.
_VERBS = {"TAXI": "taxi", "BUS": "bus", "METRO": "metro"}


def number(n: int) -> str:
    return _NUMBERS[n] if 0 <= n < len(_NUMBERS) else str(n)


def plural(n: int, word: str) -> str:
    return f"{number(n)} {word}" + ("" if n == 1 else "s")


def listed(items) -> str:
    items = [str(i) for i in items]
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}" if items else ""


def short_name(name: str) -> str:
    return name.removeprefix("Inspector ")


def tidy(text: str) -> str:
    """Engine log lines in plain words."""
    text = re.sub(r"^Game started.*?\. Detectives deployed at \[(.*)\]\.",
                  r"The detectives start at \1.", text)
    text = re.sub(r"\b(TAXI|BUS|METRO)\b", lambda m: _VERBS[m[1]], text)
    text = re.sub(r"\bat (?:the )?node (\d+)", r"at \1", text, flags=re.I)
    text = re.sub(r"\bnode (\d+)", r"\1", text, flags=re.I)
    text = text.replace(" and REVEALED at", " and was seen at").replace(" — ", ". ")
    text = text.replace(" via ", " by ")
    return text.replace("in Round ", "in round ").replace("of Round ", "of round ")


def belief(view: PublicGameView) -> list[tuple[int, float]]:
    """Every station where Mr. X could be, most likely first. Public knowledge."""
    if view.belief_state is None:
        return []
    spots = ((n, view.belief_state.probability_at(n)) for n in view.belief_state.get_possible_nodes())
    return sorted(spots, key=lambda s: (-s[1], s[0]))


def clue(view: PublicGameView) -> str:
    """What the public evidence says about where Mr. X is."""
    spots = belief(view)
    if not spots:
        return ""
    if len(spots) == 1:
        return f"Mr. X can only be at {spots[0][0]}."
    seen = view.reveal_history[-1] if view.reveal_history else None
    rides = [t.value for r, t in view.mr_x_log if seen is None or r > seen[0]]
    if len(set(rides)) == 1:
        since = plural(len(rides), f"{_VERBS[rides[0]]} ride")
    else:
        since = listed(plural(rides.count(k), f"{word} ride") for k, word in _VERBS.items() if k in rides)
    if seen:
        start = f"Seen at {seen[1]} in round {seen[0]}" + (f", then {since}." if rides else ".")
    else:
        start = f"No sighting yet, only {since}." if rides else "Mr. X has not moved yet."
    top, chance = spots[0]
    lead = (f"The strongest lead is {top}, at {chance:.0%}." if chance >= .1 and chance > spots[1][1] + 1e-9
            else "No station stands out yet.")
    return f"{start} That leaves {plural(len(spots), 'station')}. {lead}"


def next_reveal(view: PublicGameView, as_mr_x: bool = False) -> str:
    """When everyone next sees where Mr. X is, for the top bar."""
    if view.is_game_over:
        return "Game over"
    seen = {r for r, _ in view.reveal_history}
    coming = next((r for r in config.REVEAL_ROUNDS if r >= view.round_num and r not in seen), None)
    if coming is None:
        return "No reveals left"
    if coming == view.round_num:
        return f"{'You are' if as_mr_x else 'Mr. X is'} revealed this round"
    return f"Next reveal: round {coming}"


def warning(view: PublicGameView, as_mr_x: bool) -> str:
    """Told to Mr. X before a move that everyone will see."""
    if not as_mr_x or view.is_game_over or view.active_role != Role.MR_X or view.round_num not in config.REVEAL_ROUNDS:
        return ""
    return "You will be seen this round. The detectives find out where this move ends."


def sighting(view: PublicGameView, graph: CityGraph, as_mr_x: bool) -> dict | None:
    """The newest reveal: a headline, the details, and a short line for the trail."""
    if not view.reveal_history:
        return None
    round_, station = view.reveal_history[-1]
    where = f"{station}, {graph.get_node(station).name}"
    return {"round": round_, "station": station, "last": f"Last seen at {station} in round {round_}",
            "title": "You've been seen!" if as_mr_x else "Mr. X spotted!",
            "text": f"The detectives saw you at {where}." if as_mr_x else f"Mr. X is at {where}."}


def tip(view: PublicGameView, as_mr_x: bool) -> str:
    """One short line on where Mr. X could be, for the simple view."""
    spots = sorted(n for n, _ in belief(view))
    if not spots or view.is_game_over:
        return ""
    if len(spots) > MAX_RINGS:
        upcoming = next((r for r in config.REVEAL_ROUNDS if r >= view.round_num), None)
        if view.reveal_history or upcoming is None:
            return "The detectives have lost your trail." if as_mr_x else "Mr. X could be almost anywhere right now."
        return "The detectives have no idea where you are." if as_mr_x else "Nobody knows where Mr. X is yet."
    if len(spots) == 1:
        return f"The detectives know you are at {spots[0]}." if as_mr_x else f"Mr. X is at {spots[0]}."
    who = "The detectives think you are" if as_mr_x else "Mr. X is"
    if len(spots) <= 4:
        return f"{who} at {', '.join(map(str, spots[:-1]))} or {spots[-1]}."
    return f"{who} at one of the {number(len(spots))} violet rings."


def hint(controller: GameController) -> dict:
    """A good move for the human, from the same Medium AI the opponents use.

    Detectives are advised from the public view alone, so a hint can't leak
    where Mr. X is. Nothing in the match changes.
    """
    state = controller.state
    if state is None or state.is_game_over or not state.current_player.is_human:
        raise ValueError("It is not your turn.")
    player = state.current_player
    if player.role == Role.MR_X:
        trace = controller.ai_manager.choose_mr_x_move(replace(state, difficulty=Difficulty.MEDIUM))
        why = "It looks like your safest ride."
    else:
        trace = controller.ai_manager.choose_detective_move(player, state.to_public_view(), Difficulty.MEDIUM)
        why = f"It looks like {short_name(player.name)}'s best ride for the chase."
    move = trace.chosen_move
    return {"station": move.destination, "transport": move.transport.value,
            "text": f"Try the {_VERBS[move.transport.value]} to {move.destination}, "
                    f"{controller.graph.get_node(move.destination).name}. {why}"}


def explain(trace: AIDecisionTrace | None, graph: CityGraph) -> dict | None:
    """An AI decision in plain language. Callers pass only the public trace."""
    if trace is None:
        return None
    move = trace.chosen_move
    who = short_name(trace.actor_name)
    level = trace.algorithm_used.split(":", 1)[0]
    ahead = plural(trace.search_depth, "move")
    guesses = re.findall(r"N(\d+) \(\d+%\)", trace.reason_summary)
    if trace.actor_id == "mr_x":
        why = {"Easy": "Mr. X looked one move ahead and kept away from the nearest detective.",
               "Hard": f"Mr. X looked {ahead} ahead."}.get(
                   level, "Mr. X weighed distance, tickets and ways out.")
    elif level == "Hard":
        why = f"{who} suspected {listed(guesses)}, and looked {ahead} ahead." if guesses else f"{who} looked {ahead} ahead."
    elif level == "Easy":
        why = f"{who} looked one move ahead and headed for the likeliest station."
    else:
        why = f"{who} weighed the likely stations and where the other detectives stand."
    options = sorted(trace.candidates, key=lambda c: (c.move != move, -c.score))
    checked = f"{trace.nodes_explored:,} position{'' if trace.nodes_explored == 1 else 's'} checked"
    if trace.pruned_count:
        checked += f", {trace.pruned_count:,} branches skipped"
    return {
        "title": f"Why {who} took the {_VERBS[move.transport.value]} to {move.destination}",
        "why": why,
        "options": [{"station": c.move.destination, "name": graph.get_node(c.move.destination).name,
                     "transport": c.move.transport.value, "score": round(c.score)} for c in options],
        "detail": f"{checked} in {max(1, round(trace.elapsed_ms))} ms. The highest score wins.",
    }


def bar_fraction(score: float, options: list[dict]) -> float:
    """Length of a score bar, from 0.15 (worst option) to 1 (best)."""
    scores = [o["score"] for o in options]
    low, high = min(scores), max(scores)
    return 1.0 if high == low else .15 + .85 * (score - low) / (high - low)


# --------------------------------------------------------------------------
# Replay
# --------------------------------------------------------------------------
class MatchRecorder:
    """Watches a match from outside the engine, for the replay after it ends."""

    def __init__(self, controller: GameController) -> None:
        self._controller = controller
        self._rounds: list[dict] = []
        self._exits: int | None = None
        self._closest: tuple[int, int] | None = None
        self._state = None

    def start(self) -> None:
        self._rounds, self._exits, self._closest = [], None, None
        self._state = self._controller.state
        if self._state is not None:
            self._rounds.append(self._frame(0))
            self._look_ahead()

    def note(self) -> None:
        """Call after every applied move."""
        state = self._controller.state
        if state is None:
            return
        if state is not self._state:
            self.start()
            return
        played = len(state.mr_x_log)
        while len(self._rounds) <= played:
            self._rounds.append(self._frame(len(self._rounds)))
        self._rounds[played] = self._frame(played)
        distance = min(self._controller.pathfinder.distance(d.position, state.mr_x.position)
                       for d in state.detectives)
        if distance > 0 and (self._closest is None or distance <= self._closest[0]):
            self._closest = (distance, played)
        self._look_ahead()

    def _frame(self, number_: int) -> dict:
        state = self._controller.state
        log = dict(state.mr_x_log)
        return {"round": number_, "x": state.mr_x.position,
                "transport": log[number_].value if number_ in log else None,
                "detectives": [d.position for d in state.detectives]}

    def _look_ahead(self) -> None:
        state = self._controller.state
        if not state.is_game_over and state.current_player.role == Role.MR_X:
            self._exits = len(self._controller.get_legal_moves_grouped())

    def recap(self) -> dict | None:
        """The whole story, or None while any of it is still secret."""
        state = self._controller.state
        if state is None or not state.is_game_over or state is not self._state:
            return None
        caught = state.winner == Role.DETECTIVE
        node = self._controller.graph.get_node(state.mr_x.position)
        facts = []
        if state.reveal_history:
            last = state.reveal_history[-1]
            facts.append(("Sightings", listed(n for _, n in state.reveal_history)))
            facts.append(("Last sighting", f"Round {last[0]}, {self._controller.graph.get_node(last[1]).name}"))
        else:
            facts.append(("Sightings", "None"))
        captor = next((d for d in state.detectives if d.position == state.mr_x.position), None)
        if captor and self._exits is not None:
            facts.append(("Last choice", f"Mr. X had {plural(self._exits, 'station')} to run to"))
        elif self._closest:
            facts.append(("Closest call", f"{plural(self._closest[0], 'stop').capitalize()} away in round {self._closest[1]}"))
        who, start = (captor, config.DETECTIVE_INITIAL_TICKETS) if captor else (state.mr_x, config.MR_X_INITIAL_TICKETS)
        used = [f"{start[t.value] - who.tickets[t]} {_VERBS[t.value]}" for t in Transport]
        facts.append((f"{short_name(who.name)}'s tickets used", ", ".join(used)))
        if captor:
            story = f"{captor.name} made the arrest at {node.node_id}, {node.name}, in round {len(state.mr_x_log)}."
        elif caught:
            story = f"Mr. X had nowhere left to go from {node.node_id}, {node.name}."
        elif len(state.mr_x_log) >= state.max_rounds:
            story = f"Mr. X lasted all {state.max_rounds} rounds and slipped away from {node.node_id}, {node.name}."
        else:
            story = f"No detective could move in round {len(state.mr_x_log)}. Mr. X got away from {node.node_id}, {node.name}."
        title = "Mr. X is caught" if captor else "Mr. X is cornered" if caught else "Mr. X got away"
        return {"title": title, "story": story,
                "facts": facts, "rounds": [dict(f) for f in self._rounds]}
