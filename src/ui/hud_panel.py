"""Everything around the map: the top bar and the move panel."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from src import config, presentation
from src.core.graph import CityGraph
from src.core.models import Role, Transport
from src.ui import theme
from src.ui.scene import Scene
from src.ui.widgets import Button, draw_text, icon, paragraph, piece, wrap

if TYPE_CHECKING:
    from src.ui.app import ScotlandYardApp

TOP_H = 64
TRAIL_H = 54   # Mr. X's latest rides, under the map.


class HudPanel:
    """Draws the match frame. `buttons` lists what can be pressed, main actions first."""

    def __init__(self, graph: CityGraph) -> None:
        self.graph = graph
        self.buttons: list[Button] = []
        self.panel = pygame.Rect(0, 0, 0, 0)
        self.body = pygame.Rect(0, 0, 0, 0)   # The part that scrolls, above tickets and Confirm.
        self.trail = pygame.Rect(0, 0, 0, 0)
        self.scrub: pygame.Rect | None = None
        self.scroll = 0
        self._content = 0
        self._mouse = (-1, -1)

    def handle_click(self, pos: tuple[int, int]) -> str | None:
        # The last drawn is on top.
        return next((b.action_id for b in reversed(self.buttons) if b.contains(pos)), None)

    def scroll_by(self, amount: int) -> None:
        self.scroll = max(0, min(self._content - self.body.height, self.scroll + amount))

    def reveal(self, rect: pygame.Rect) -> None:
        """Scroll until a focused button is in view."""
        if rect.bottom > self.body.bottom - 8:
            self.scroll_by(rect.bottom - self.body.bottom + 8)
        elif rect.top < self.body.top + 8:
            self.scroll_by(rect.top - self.body.top - 8)

    def layout(self, size: tuple[int, int], over: bool) -> pygame.Rect:
        """Place the panel and return the space left for the map."""
        w, h = size
        panel_w = (420 if over else 372) if w >= 1181 else (350 if over else 324)
        self.panel = pygame.Rect(w - panel_w - 16, TOP_H, panel_w, h - TOP_H - 16)
        self.body = self.panel.copy()
        if not over:
            self.body.height -= 116
        self.trail = pygame.Rect(16, h - TRAIL_H - 14, w - panel_w - 48, TRAIL_H)
        return pygame.Rect(16, TOP_H, self.trail.width, self.trail.top - TOP_H - 18)

    def draw(self, surface: pygame.Surface, app: ScotlandYardApp, scene: Scene, mouse_pos: tuple[int, int]) -> None:
        self.buttons, self.scrub, self._mouse = [], None, mouse_pos
        over = scene.view.is_game_over
        self._top_bar(surface, scene)
        surface.set_clip(self.body)
        if over:
            pygame.draw.rect(surface, theme.TICKET, self.panel, border_radius=6)
            bottom = self._result(surface, app, scene, self.panel.inflate(-56, 0), self.panel.y + 26 - self.scroll)
        else:
            bottom = self._turn(surface, app, scene, self.panel, self.panel.y + 2 - self.scroll)
        self._content = bottom + 8 + self.scroll - self.body.y
        self.scroll_by(0)
        if self._content > self.body.height:   # Slim scroll mark.
            share = self.body.height / self._content
            pygame.draw.rect(surface, theme.TICKET_EDGE if over else theme.RAIL, pygame.Rect(
                self.panel.right - 5 if over else self.panel.right + 6, self.body.y + round(self.scroll * share), 4,
                round(self.body.height * share)), border_radius=2)
        surface.set_clip(None)
        if not over:
            self._footer(surface, app, scene)
        self._trail(surface, app, scene)

    def _trail(self, surface: pygame.Surface, app: ScotlandYardApp, scene: Scene) -> None:
        """The latest rides. Match details lists all twenty rounds."""
        view, box = scene.view, self.trail
        seen = presentation.sighting(view, self.graph, scene.as_mr_x)
        draw_text(surface, "Your trail" if scene.as_mr_x else "Mr. X's trail", 20, theme.TICKET, (box.x, box.y + 4), "sign")
        draw_text(surface, seen["last"] if seen else "Not seen yet", 15, theme.HAZE, (box.x, box.y + 30))
        more = pygame.Rect(box.right - 84, box.y + 6, 84, 42)
        left, rounds = box.x + 200, len(view.mr_x_log)
        fits = min(8, (more.x - 16 - left) // 56)
        for i, r in enumerate(range(max(1, rounds - fits + 1), rounds + 1)):
            spot = pygame.Rect(left + i * 56, box.y, 50, box.height)
            if stub(surface, view, r, spot):
                self._add(surface, spot, f"Round {r}", f"reveal:{r}", clip=False, style="bare")
                if app.focused_round == r:
                    pygame.draw.rect(surface, theme.SUSPICION, spot.inflate(6, 6), 3, border_radius=6)
        if not rounds:
            draw_text(surface, "No rides yet", 16, theme.HAZE, (left, box.centery), anchor="midleft")
        self._add(surface, more, "See all", "details", clip=False, size=16)

    def draw_whole_map(self, surface: pygame.Surface, area: pygame.Rect) -> None:
        """A way back once the map is zoomed. Drawn after the map, on top of it."""
        self._add(surface, pygame.Rect(area.x + 12, area.y + 12, 156, 42), "Show whole map", "zoom_fit", clip=False)

    def _add(self, surface: pygame.Surface, rect: pygame.Rect, label: str, action: str, clip: bool = True, **more) -> Button:
        button = Button(rect, label, action, clip=self.body if clip else None, **more)
        button.draw(surface, self._mouse)
        self.buttons.append(button)
        return button

    def _top_bar(self, surface, scene: Scene) -> None:
        w, mid, view = surface.get_width(), TOP_H // 2, scene.view
        logo(surface, (20, mid - 15))
        draw_text(surface, "Scotland Yard", 26, theme.TICKET, (62, mid), "title", "midleft")
        for x, label, action in ((w - 98, "Menu", "options"), (w - 184, "Help", "help")):
            self._add(surface, pygame.Rect(x, 10, 78, 42), label, action, clip=False, size=16)
        rounds, reveal = f"Round {view.round_num} of {view.max_rounds}", presentation.next_reveal(view, scene.as_mr_x)
        width = theme.font(26, "title").size(rounds)[0]
        x = (w - width - 14 - theme.font(17).size(reveal)[0]) // 2
        draw_text(surface, rounds, 26, theme.TICKET, (x, mid), "title", "midleft")
        soon = presentation.warning(view, scene.as_mr_x)
        draw_text(surface, reveal, 17, theme.ALERT if soon else theme.HAZE, (x + width + 14, mid + 2), anchor="midleft")

    # --------------------------------------------------------- move panel --
    def _turn(self, surface, app, scene: Scene, box: pygame.Rect, y: int) -> int:
        """Who moves and where they can go. Confirm Move is in the footer."""
        view, me = scene.view, scene.view.active_player_id
        lesson = app.lesson()
        if lesson:
            lines, done = wrap(lesson, 16, "bold", box.width - 28), app.coach >= 3
            height = 22 + 22 * len(lines) + (48 if done else 0)
            pygame.draw.rect(surface, theme.SUSPICION, (box.x, y, box.width, height), border_radius=4)
            end = paragraph(surface, lesson, 16, theme.NIGHT, (box.x + 14, y + 10), box.width - 28, "bold", 22)
            if done:
                self._add(surface, pygame.Rect(box.x + 14, end + 6, 130, 38), "Keep playing", "coach_done")
            y += height + 14
        danger = presentation.warning(view, scene.as_mr_x)
        if danger:
            lines = wrap(danger, 16, "bold", box.width - 68)
            height = 22 + 22 * len(lines)
            pygame.draw.rect(surface, theme.ALERT, (box.x, y, box.width, height), border_radius=4)
            eye = icon("eye", 26, theme.NIGHT)
            surface.blit(eye, eye.get_rect(midleft=(box.x + 14, y + height // 2)))
            paragraph(surface, danger, 16, theme.NIGHT, (box.x + 54, y + 10), box.width - 68, "bold", 22)
            y += height + 14
        names = {"mr_x": "Mr. X", **{d.id: presentation.short_name(d.name) for d in view.detectives}}
        surface.blit(piece(me, 42), (box.x, y + 4))
        if not scene.human_turn:
            draw_text(surface, f"{names[me]} is moving…", 31, theme.TICKET, (box.x + 56, y + 25), "title", "midleft")
            y += 66
        else:
            here = scene.position_of(me)
            draw_text(surface, f"Move {names[me]}", 31, theme.TICKET, (box.x + 56, y - 3), "title")
            seen = bool(view.reveal_history) and view.reveal_history[-1][1] == here
            at = (f"You are at station {here}." if me != "mr_x" else f"They saw you at {here}." if seen
                  else f"You are hidden at {here}.")
            draw_text(surface, f"{at} Where to?", 17, theme.HAZE, (box.x + 56, y + 32), max_width=box.width - 56)
            y += 64
            if scene.switch:
                x = draw_text(surface, "or move", 16, theme.HAZE, (box.x, y + 20), anchor="midleft").right + 8
                for who in scene.switch:
                    width = 52 + theme.font(15, "bold").size(names[who])[0]
                    self._add(surface, pygame.Rect(x, y, width, 40), names[who], f"detective:{who}", style="swap", icon=who)
                    x += width + 6
                y += 52
            y = self._destinations(surface, app, scene, box, y)
        if app.advice:
            return paragraph(surface, app.advice, 17, theme.TICKET, (box.x, y), box.width, leading=24)
        if app.show_belief_overlay and scene.tip:
            return paragraph(surface, scene.tip, 17, theme.HAZE, (box.x, y), box.width, leading=24)
        return y

    def _destinations(self, surface, app, scene: Scene, box: pygame.Rect, y: int) -> int:
        rides = [(station, t) for t in Transport for station in sorted(scene.legal) if t in scene.legal[station]]
        if not rides:
            y = paragraph(surface, "The rides from here are hidden.", 17, theme.HAZE, (box.x, y), box.width) + 8
            self._add(surface, pygame.Rect(box.x, y, 160, 44), "Show all rides", "filter:ALL")
            return y + 64
        height, gap = (46, 9) if surface.get_height() <= 760 else (56, 12)
        width = (box.width - 10) // 2
        for i, (station, ride) in enumerate(rides):
            spot = pygame.Rect(box.x + (i % 2) * (width + 10), y + (i // 2) * (height + gap), width, height)
            self._add(surface, spot, f"{ride.value.title()} → {station}", f"quick_move:{station}:{ride.value}", style="dest",
                      icon=ride, selected=app.selected_destination == station and app.selected_transport == ride)
        return y + (len(rides) + 1) // 2 * (height + gap) + 8

    def _footer(self, surface, app, scene: Scene) -> None:
        """Tickets in one row, and one button once a ride is chosen. Always in sight."""
        box, view = self.panel, scene.view
        y = self.body.bottom + 22
        draw_text(surface, "Tickets left", 17, theme.HAZE, (box.x, y), anchor="midleft")
        mine = view.mr_x_tickets if scene.as_mr_x else next(
            (d.tickets for d in view.detectives if d.id == view.active_player_id), view.detectives[0].tickets)
        purse(surface, mine, box.right, y)
        if scene.human_turn and app.selected_destination is not None and app.selected_transport is not None:
            self._add(surface, pygame.Rect(box.x, box.bottom - 68, box.width, 62), "Confirm Move", "confirm_move",
                      clip=False, style="main", size=28)

    # ------------------------------------------------------------- result --
    def _result(self, surface, app, scene: Scene, box: pygame.Rect, y: int) -> int:
        view, recap = scene.view, scene.recap
        won = (view.winner == Role.MR_X) == scene.as_mr_x
        title = recap["title"] if recap else "Mr. X got away" if view.winner == Role.MR_X else "Mr. X is caught"
        size = 68 if surface.get_height() > 760 else 54
        y = paragraph(surface, "You win!" if won else "You lose this one.", 19, theme.NIGHT, (box.x, y), box.width, "bold") + 4
        y = paragraph(surface, title, size, theme.NIGHT, (box.x, y), box.width, "title", round(size * .95)) + 24
        y = paragraph(surface, recap["story"] if recap else view.game_over_reason, 19, theme.NIGHT, (box.x, y), box.width, leading=27) + 24
        if recap:
            y = paragraph(surface, "Replay the chase", 20, theme.NIGHT, (box.x, y), box.width, "sign", 24) + 8
            self._add(surface, pygame.Rect(box.x, y, 48, 44), "", "replay", style="dark")
            x, mid = box.x + 24, y + 22
            if app.replay_playing:
                for dx in (-6, 2):
                    pygame.draw.rect(surface, theme.TICKET, (x + dx, mid - 7, 4, 14))
            else:
                pygame.draw.polygon(surface, theme.TICKET, [(x - 5, mid - 8), (x - 5, mid + 8), (x + 8, mid)])
            last = max(1, len(recap["rounds"]) - 1)
            line = pygame.Rect(box.x + 68, mid - 3, box.width - 68 - 80, 6)
            pygame.draw.rect(surface, theme.TICKET_EDGE, line, border_radius=3)
            at = line.x + round(line.width * app.replay_round / last)
            pygame.draw.rect(surface, theme.NIGHT, (line.x, line.y, at - line.x, 6), border_radius=3)
            pygame.draw.circle(surface, theme.NIGHT, (at, mid), 9)
            self.scrub = line.inflate(20, 32)
            draw_text(surface, f"Round {app.replay_round}" if app.replay_round else "Start", 20, theme.NIGHT, (box.right, mid), "title", "midright")
            y += 68
        y = max(y, self.panel.bottom - 150 - self.scroll)
        self._add(surface, pygame.Rect(box.x, y, box.width, 56), "Play again", "play_again", style="dark", size=26)
        half = (box.width - 8) // 2
        self._add(surface, pygame.Rect(box.x, y + 70, half, 48), "Switch sides", "switch_sides", style="outline")
        self._add(surface, pygame.Rect(box.right - half, y + 70, half, 48), "Main menu", "goto_menu", style="outline")
        return y + 126


def stub(surface: pygame.Surface, view, r: int, box: pygame.Rect) -> bool:
    """One round of Mr. X's journey. True if it shows a sighting you can select."""
    ride, seen = dict(view.mr_x_log).get(r), dict(view.reveal_history)
    now, found = r == view.round_num and not view.is_game_over and not ride, bool(ride) and r in seen
    pygame.draw.rect(surface, theme.TICKET if found else theme.RAISED if ride else theme.NIGHT, box, border_radius=4)
    if now:
        pygame.draw.rect(surface, theme.TICKET, box, 2, border_radius=4)
    draw_text(surface, str(r), 14, theme.INK_SOFT if found else theme.TICKET if now else theme.HAZE, (box.centerx, box.y + 12), "sign", "center")
    at = (box.centerx, box.bottom - 18)
    if found:
        small, number = icon(ride, 13), theme.text(str(seen[r]), 18, "title", theme.NIGHT)
        x = box.centerx - (15 + number.get_width()) // 2
        surface.blit(small, small.get_rect(midleft=(x, at[1])))
        surface.blit(number, number.get_rect(midleft=(x + 15, at[1])))
    elif ride or r in config.REVEAL_ROUNDS:
        art = icon(ride, 22) if ride else icon("eye", 17, theme.TICKET if now else theme.HAZE)
        surface.blit(art, art.get_rect(center=at))
    return found


def purse(surface: pygame.Surface, tickets, right: int, y: int) -> None:
    """Taxi, bus and metro tickets in one row, ending at `right`."""
    for i, kind in enumerate(Transport):
        x = right - 178 + i * 62
        art = icon(kind, 20)
        surface.blit(art, art.get_rect(midleft=(x, y)))
        draw_text(surface, str(tickets.get(kind, 0)), 21, theme.TICKET if tickets.get(kind) else theme.HAZE, (x + 27, y), "sign", "midleft")


def logo(surface: pygame.Surface, at: tuple[int, int], size: int = 30) -> None:
    """A travel ticket with an X, notched like a real stub."""
    def paint(big: pygame.Surface, z: int) -> None:
        k = size * z / 30
        pygame.draw.rect(big, theme.TICKET, (2 * k, 5 * k, 26 * k, 20 * k))
        for x in (2, 28):
            pygame.draw.circle(big, (0, 0, 0, 0), (x * k, 15 * k), 3 * k)
        for a, b in (((10, 9.5), (20, 20.5)), ((20, 9.5), (10, 20.5))):
            pygame.draw.line(big, theme.NIGHT, (a[0] * k, a[1] * k), (b[0] * k, b[1] * k), round(3.6 * k))
    surface.blit(theme.sprite(("logo",), (size, size), paint), at)
