"""Boxes over the match: Menu, Help, Match details, Settings and leaving a match."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from src import presentation
from src.core.models import Transport
from src.ui import theme
from src.ui.hud_panel import purse, stub
from src.ui.scene import Scene
from src.ui.widgets import Button, draw_text, icon, paragraph, piece, wrap

if TYPE_CHECKING:
    from src.ui.app import ScotlandYardApp


class Dialog:
    """Draws `app.modal` and returns its buttons."""

    def __init__(self, app: ScotlandYardApp, mouse_pos: tuple[int, int]) -> None:
        self.app, self.surface, self.mouse = app, app.screen, mouse_pos
        self.buttons: list[Button] = []

    def draw(self) -> list[Button]:
        w, h = self.surface.get_size()
        veil = pygame.Surface((w, h))
        veil.fill(theme.UNDER)
        veil.set_alpha(215)
        self.surface.blit(veil, (0, 0))
        getattr(self, f"_{self.app.modal}")()
        return self.buttons

    def _box(self, width: int, height: int, title: str) -> pygame.Rect:
        """The frame. Returns the space inside it, below the title."""
        w, h = self.surface.get_size()
        box = pygame.Rect(0, 0, width, height)
        box.center = (w // 2, h // 2)
        pygame.draw.rect(self.surface, theme.PANEL, box, border_radius=6)
        draw_text(self.surface, title, 34, theme.TICKET, (box.x + 28, box.y + 18), "title")
        return pygame.Rect(box.x + 28, box.y + 74, width - 56, height - 74 - 24)

    def _add(self, rect: pygame.Rect, label: str, action: str, **more) -> None:
        button = Button(rect, label, action, **more)
        button.draw(self.surface, self.mouse)
        self.buttons.append(button)

    def _row(self, box: pygame.Rect, y: int, height: int, items: list[tuple[str, str, dict]]) -> None:
        width = (box.width - 8 * (len(items) - 1)) // len(items)
        for i, (label, action, more) in enumerate(items):
            self._add(pygame.Rect(box.x + i * (width + 8), y, width, height), label, action, **more)

    def _options(self) -> None:
        over = self.app.current_scene().view.is_game_over
        rows = [("Match details", "details"), ("Settings", "settings"), ("Restart match", "restart_game"), ("Leave to main menu", "goto_menu")]
        rows.insert(0, ("Back to the result" if over else "Keep playing", "modal_close"))
        box = self._box(480, 74 + 56 * 5 + (84 if over else 176) + 24, "Menu")
        y = box.y
        for label, action in rows:
            self._add(pygame.Rect(box.x, y, box.width, 46), label, action, size=17, style="main" if action == "modal_close" else "plain")
            y += 56
        if not over:
            draw_text(self.surface, "Show on the map", 20, theme.TICKET, (box.x, y + 4), "sign")
            self._row(box, y + 36, 44, [(t.value.title(), f"filter:{t.value}", {
                "style": "filter", "icon": t, "selected": t not in self.app.hidden_routes}) for t in Transport])
            y += 92
        draw_text(self.surface, "Zoom", 20, theme.TICKET, (box.x, y + 4), "sign")
        self._row(box, y + 36, 44, [("Zoom in", "zoom_in", {}), ("Zoom out", "zoom_out", {}), ("Whole map", "zoom_fit", {})])

    def _help(self) -> None:
        scene = self.app.current_scene()
        steps = [wrap(step, 18, "body", 540 - 56 - 52) for step in presentation.HELP[scene.mode.value]]
        box = self._box(540, 74 + sum(max(38, 25 * len(s)) + 14 for s in steps) + 142, "How to move")
        y = box.y
        for i, lines in enumerate(steps, 1):
            tall = max(38, 25 * len(lines))
            pygame.draw.circle(self.surface, theme.TICKET, (box.x + 18, y + tall // 2), 18)
            draw_text(self.surface, str(i), 22, theme.NIGHT, (box.x + 18, y + tall // 2), "title", "center")
            for j, line in enumerate(lines):
                draw_text(self.surface, line, 18, theme.TICKET, (box.x + 52, y + tall // 2 + round((j - (len(lines) - 1) / 2) * 25)), anchor="midleft")
            y += tall + 14
        more = [("Suggest a move", "hint", {"size": 16})] if scene.human_turn else []
        self._row(box, y + 4, 46, [*more, ("Full rules", "rules", {"size": 16})])
        self._add(pygame.Rect(box.x, y + 62, box.width, 50), "Got it", "modal_close", style="main", size=22)

    def _settings(self) -> None:
        box = self._box(540, 82 + 64 * len(presentation.SETTINGS) + 74, "Settings")
        for i, (key, label, note, _) in enumerate(presentation.SETTINGS):
            self._add(pygame.Rect(box.x, box.y + 4 + i * 64, box.width, 64), label, f"set:{key}", style="toggle", detail=note,
                      selected=getattr(self.app, self.app._SETTINGS[key]))
        self._add(pygame.Rect(box.x, box.bottom - 42, 110, 42), "Done", "modal_close", style="main")

    def _confirm(self) -> None:
        box = self._box(460, 196, "Leave this match?")
        paragraph(self.surface, f"You are in round {self.app.controller.state.round_num}. A new match replaces it.", 16, theme.HAZE,
                  (box.x, box.y - 4), box.width)
        self._add(pygame.Rect(box.x, box.bottom - 44, 170, 42), "Start new match", "confirm_leave", style="main")
        self._add(pygame.Rect(box.x + 182, box.bottom - 44, 140, 42), "Keep playing", "modal_close")

    # ------------------------------------------------------ match details --
    def _details(self) -> None:
        scene, view = self.app.current_scene(), self.app.current_scene().view
        box = self._box(min(980, self.surface.get_width() - 60), 616, "Match details")
        self._add(pygame.Rect(box.right - 110, box.y - 56, 110, 42), "Close", "modal_close", style="main")
        self._heading("Tickets Mr. X has used", box.x, box.y)
        self._log(scene, pygame.Rect(box.x, box.y + 32, box.width, 56))
        half = (box.width - 40) // 2
        left, right, y = box.x, box.x + half + 40, box.y + 108
        self._heading("Everyone's tickets", left, y)
        people = [("mr_x", "Mr. X", scene.mr_x_pos, view.mr_x_tickets)]
        people += [(d.id, presentation.short_name(d.name), d.position, d.tickets) for d in view.detectives]
        for i, (who, name, at, tickets) in enumerate(people):
            mid = y + 50 + i * 38
            badge = piece(who, 26)
            self.surface.blit(badge, badge.get_rect(midleft=(left, mid)))
            label = draw_text(self.surface, name, 16, theme.TICKET, (left + 34, mid), "bold", "midleft")
            draw_text(self.surface, f"at {at}" if at else "hidden", 15, theme.HAZE, (label.right + 7, mid), anchor="midleft")
            purse(self.surface, tickets, left + half, mid)
        self._heading("Latest moves", left, y + 204)
        end = y + 236
        for i, event in enumerate(reversed(view.event_log[-4:])):
            end = paragraph(self.surface, presentation.tidy(event), 15, theme.HAZE if i else theme.TICKET, (left, end), half, leading=20) + 3
        end = y
        if self.app.show_belief_overlay and scene.clue and not view.is_game_over:
            clue = scene.clue
            if scene.as_mr_x:
                clue = clue.replace("Mr. X", "you")
                clue = clue[0].upper() + clue[1:]
            self._heading("Where they think you are" if scene.as_mr_x else "Where Mr. X could be", right, y)
            end = paragraph(self.surface, clue, 16, theme.HAZE, (right, y + 32), half, leading=22) + 18
        if scene.explain:
            self._reasons(scene.explain, pygame.Rect(right, end, half, 0))

    def _heading(self, words: str, x: int, y: int) -> None:
        draw_text(self.surface, words, 20, theme.TICKET, (x, y), "sign")

    def _reasons(self, told: dict, box: pygame.Rect) -> None:
        self._heading(told["title"], box.x, box.y)
        y = paragraph(self.surface, told["why"], 16, theme.HAZE, (box.x, box.y + 32), box.width, leading=22) + 5
        for i, option in enumerate(told["options"][:4]):
            self.surface.blit(icon(Transport(option["transport"]), 18), (box.x, y + 4))
            draw_text(self.surface, str(option["station"]), 19, theme.TICKET, (box.x + 26, y + 13), "title", "midleft")
            track = pygame.Rect(box.x + 54, y + 9, box.width - 54 - 60, 8)
            pygame.draw.rect(self.surface, theme.RAISED, track)
            track.width = round(track.width * presentation.bar_fraction(option["score"], told["options"]))
            pygame.draw.rect(self.surface, theme.HAZE if i else theme.TICKET, track)
            draw_text(self.surface, f"{option['score']:,}".replace("-", "−"), 14, theme.HAZE, (box.right, y + 13), anchor="midright")
            y += 27
        paragraph(self.surface, told["detail"], 15, theme.HAZE, (box.x, y + 3), box.width)

    def _log(self, scene: Scene, area: pygame.Rect) -> None:
        """One stub per round. A cream stub shows its sighting on the map."""
        view = scene.view
        gap = 4
        width = (area.width + gap) / view.max_rounds - gap
        for r in range(1, view.max_rounds + 1):
            box = pygame.Rect(round(area.x + (r - 1) * (width + gap)), area.y, round(width), area.height)
            if stub(self.surface, view, r, box):
                self._add(box, f"Round {r}", f"reveal:{r}", style="bare")
