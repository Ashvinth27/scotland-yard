"""Icons, player pieces, buttons and text helpers for the Pygame interface."""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import pygame

from src.core.models import Transport
from src.ui import theme

_CAR = [(5, 13), (7, 8), (17, 8), (19, 13), (19, 18), (16, 18), (16, 16.5), (8, 16.5), (8, 18), (5, 18)]
_CAR_WINDOW = [(8.4, 9.6), (15.6, 9.6), (16.6, 12.5), (7.4, 12.5)]
_LETTER_M = [(6, 17), (6, 7), (8.6, 7), (12, 12.5), (15.4, 7), (18, 7), (18, 17), (15.5, 17),
             (15.5, 11.3), (12, 16.5), (8.5, 11.3), (8.5, 17)]
_STROKES = {
    "eye": [[(2 + 20 * t / 12, 12 - 6.5 * math.sin(math.pi * t / 12)) for t in range(13)],
            [(2 + 20 * t / 12, 12 + 6.5 * math.sin(math.pi * t / 12)) for t in range(13)],
            [(12 + 2.5 * math.cos(a * math.pi / 6), 12 + 2.5 * math.sin(a * math.pi / 6)) for a in range(13)]],
}


def icon(name: Transport | str, size: int, color: theme.Color = theme.HAZE) -> pygame.Surface:
    """Travel icon (shape and colour differ per network) or a line icon."""
    def paint(big: pygame.Surface, zoom: int) -> None:
        k = size * zoom / 24

        def at(points):
            return [(x * k, y * k) for x, y in points]

        def box(x, y, w, h):
            return pygame.Rect(round(x * k), round(y * k), round(w * k), round(h * k))

        if name in _STROKES:
            for points in _STROKES[name]:
                stroke(big, at(points), max(1, 2.2 * k), color)
            return
        ink = theme.TRANSPORT[Transport(name)]
        if name == Transport.TAXI:
            pygame.draw.rect(big, ink, box(1, 1, 22, 22), border_radius=round(6 * k))
            pygame.draw.polygon(big, theme.NIGHT, at(_CAR))
            pygame.draw.polygon(big, ink, at(_CAR_WINDOW))
        elif name == Transport.BUS:
            pygame.draw.rect(big, ink, box(1, 1, 22, 22), border_radius=round(2 * k))
            for part in ((6, 5, 12, 12), (7.5, 16.8, 2.5, 2.2), (14, 16.8, 2.5, 2.2)):
                pygame.draw.rect(big, theme.NIGHT, box(*part))
            pygame.draw.rect(big, ink, box(7.7, 7, 8.6, 5))
        else:
            pygame.draw.circle(big, ink, (12 * k, 12 * k), 11 * k)
            pygame.draw.polygon(big, theme.NIGHT, at(_LETTER_M))
    return theme.sprite(("icon", str(name), color), (size, size), paint)


def stroke(surface: pygame.Surface, points: list[tuple[float, float]], width: float, color) -> None:
    """A thick line with round joints, which `pygame.draw.lines` cannot do."""
    half = width / 2
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        length = math.hypot(bx - ax, by - ay)
        if length:
            nx, ny = (ay - by) / length * half, (bx - ax) / length * half
            pygame.draw.polygon(surface, color, [(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny), (ax - nx, ay - ny)])
    for x, y in points:
        pygame.draw.circle(surface, color, (x, y), half)


def piece(player_id: str, size: int) -> pygame.Surface:
    """Flat player badge for lists and headings."""
    def paint(big: pygame.Surface, zoom: int) -> None:
        r = size * zoom / 2
        pygame.draw.circle(big, theme.TICKET, (r, r), r)
        pygame.draw.circle(big, theme.PLAYER[player_id], (r, r), r * .86)
        mark = theme.font(size * zoom * .62, "title").render(theme.PLAYER_MARK[player_id], True, theme.PLAYER_INK[player_id])
        big.blit(mark, mark.get_rect(center=(r, r)))
    return theme.sprite(("piece", player_id), (size, size), paint)


def draw_text(surface: pygame.Surface, words: str, size: int, color: theme.Color, pos: tuple[int, int],
              face: str = "body", anchor: str = "topleft", max_width: int | None = None) -> pygame.Rect:
    if max_width is not None:
        words = shorten(words, size, face, max_width)
    drawn = theme.text(words, size, face, color)
    rect = drawn.get_rect(**{anchor: pos})
    surface.blit(drawn, rect)
    return rect


@lru_cache(maxsize=600)
def shorten(words: str, size: int, face: str, width: int) -> str:
    measure = theme.font(size, face).size
    if measure(words)[0] <= width:
        return words
    while words and measure(words + "…")[0] > width:
        words = words[:-1]
    return words.rstrip() + "…"


@lru_cache(maxsize=600)   # Measuring text is the slowest part of a frame.
def wrap(words: str, size: int, face: str, width: int) -> tuple[str, ...]:
    measure = theme.font(size, face).size
    lines: list[str] = []
    for word in words.split():
        if lines and measure(f"{lines[-1]} {word}")[0] <= width:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    return tuple(lines)


def paragraph(surface: pygame.Surface, words: str, size: int, color: theme.Color, pos: tuple[int, int],
              width: int, face: str = "body", leading: int | None = None) -> int:
    """Draw wrapped text and return the y position below it."""
    x, y = pos
    for line in wrap(words, size, face, width):
        draw_text(surface, line, size, color, (x, y), face)
        y += leading or round(size * 1.36)
    return y


@dataclass
class Button:
    """A piece with an edge that sits on the table. Cream means chosen or main."""

    rect: pygame.Rect
    label: str
    action_id: str
    style: str = "plain"  # plain, main, dest, filter, swap, side, outline, dark, bare, toggle
    selected: bool = False
    enabled: bool = True
    size: int = 15
    icon: Transport | str | None = None
    detail: str = ""
    clip: pygame.Rect | None = None
    hovered: bool = False

    def contains(self, pos: tuple[int, int]) -> bool:
        return (self.enabled and self.rect.collidepoint(pos)
                and (self.clip is None or self.clip.collidepoint(pos)))

    def draw(self, surface: pygame.Surface, mouse_pos: tuple[int, int]) -> None:
        self.hovered = self.contains(mouse_pos)
        if self.style == "bare":
            return
        if self.style == "toggle":
            self._draw_toggle(surface)
            return
        fill, edge, border, ink, depth = theme.RAISED, theme.UNDER, theme.RAIL, theme.TICKET, 4
        if self.style == "side":
            fill = theme.PANEL
        if self.hovered:
            fill = theme.HOVER
        if not self.enabled:
            fill, border, ink, depth = theme.PANEL, theme.RAIL, theme.HAZE, 0
        elif self.style == "filter":
            if not self.selected:
                fill, ink, depth = theme.PANEL, theme.HAZE, 0
        elif self.style == "swap":
            fill = border = theme.RAISED if self.hovered else theme.NIGHT
            depth = 0
        elif self.selected or self.style == "main":
            fill = border = (255, 253, 246) if self.hovered else theme.TICKET
            edge, ink = theme.TICKET_EDGE, theme.NIGHT
        elif self.style == "dark":
            fill, border, edge = theme.NIGHT, theme.NIGHT, theme.INK_SOFT
        elif self.style == "outline":
            fill, border, ink, depth = (228, 224, 212) if self.hovered else theme.TICKET, theme.NIGHT, theme.NIGHT, 0
        if depth:
            pygame.draw.rect(surface, edge, self.rect.move(0, depth), border_radius=4)
        pygame.draw.rect(surface, fill, self.rect, border_radius=4)
        pygame.draw.rect(surface, border, self.rect, 1, border_radius=4)
        getattr(self, f"_draw_{self.style}", self._draw_plain)(surface, ink)

    def _draw_plain(self, surface: pygame.Surface, ink: theme.Color) -> None:
        big = self.style in ("main", "dark") and self.size >= 20
        draw_text(surface, self.label, self.size, ink, self.rect.center, "title" if big else "bold", "center",
                  self.rect.width - 12)

    def _draw_filter(self, surface: pygame.Surface, ink: theme.Color) -> None:
        """A kind of route: struck through while it is hidden."""
        picture = icon(self.icon, 20)
        width = 27 + theme.font(15, "bold").size(self.label)[0]
        x = self.rect.centerx - width // 2
        if not self.selected:
            picture = picture.copy()
            picture.set_alpha(90)
        surface.blit(picture, picture.get_rect(midleft=(x, self.rect.centery)))
        words = draw_text(surface, self.label, 15, ink, (x + 27, self.rect.centery), "bold", "midleft")
        if not self.selected:
            pygame.draw.line(surface, ink, (words.x, words.centery + 1), (words.right, words.centery + 1))

    def _draw_swap(self, surface: pygame.Surface, ink: theme.Color) -> None:
        badge = piece(str(self.icon), 24)
        width = 32 + theme.font(15, "bold").size(self.label)[0]
        x = self.rect.centerx - width // 2
        surface.blit(badge, badge.get_rect(midleft=(x, self.rect.centery)))
        draw_text(surface, self.label, 15, ink, (x + 32, self.rect.centery), "bold", "midleft")

    def _draw_dest(self, surface: pygame.Surface, ink: theme.Color) -> None:
        picture = icon(self.icon, 24)
        surface.blit(picture, picture.get_rect(midleft=(self.rect.x + 12, self.rect.centery)))
        ride, _, station = self.label.partition(" → ")
        x, y = draw_text(surface, ride, 24, ink, (self.rect.x + 46, self.rect.centery), "title", "midleft").right + 8, self.rect.centery
        for a, b in (((0, 0), (15, 0)), ((10, -5), (15, 0)), ((10, 5), (15, 0))):   # The font has no arrow.
            pygame.draw.line(surface, ink, (x + a[0], y + a[1]), (x + b[0], y + b[1]), 2)
        draw_text(surface, station, 24, ink, (x + 23, y), "title", "midleft")

    def _draw_side(self, surface: pygame.Surface, ink: theme.Color) -> None:
        draw_text(surface, self.label, 32, ink, (self.rect.x + 18, self.rect.y + 12), "title")
        lines = wrap(self.detail, 16, "body", self.rect.width - 34)
        for i, line in enumerate(lines):
            draw_text(surface, line, 16, ink, (self.rect.x + 18, self.rect.bottom - 12 - (len(lines) - i) * 21))

    def _draw_toggle(self, surface: pygame.Surface) -> None:
        pygame.draw.line(surface, theme.RAIL, self.rect.topleft, self.rect.topright)
        draw_text(surface, self.label, 17, theme.TICKET, (self.rect.x, self.rect.y + 10), "bold")
        draw_text(surface, self.detail, 15, theme.HAZE, (self.rect.x, self.rect.y + 33))
        box = pygame.Rect(self.rect.right - 52, self.rect.centery - 14, 52, 28)
        pygame.draw.rect(surface, theme.TICKET if self.selected else theme.UNDER, box, border_radius=4)
        pygame.draw.rect(surface, theme.TICKET if self.selected or self.hovered else theme.HAZE, box, 1, border_radius=4)
        knob = pygame.Rect(box.x + (27 if self.selected else 3), box.y + 3, 22, 22)
        pygame.draw.rect(surface, theme.NIGHT if self.selected else theme.HAZE, knob, border_radius=3)
