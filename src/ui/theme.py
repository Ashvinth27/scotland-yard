"""Colours, bundled fonts and cached drawing for the Pygame interface.

The colours come from `src/presentation.py`, which the browser version also uses.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable

import pygame

from src import config
from src.core.models import Transport
from src.presentation import ASSETS, ON_PLAYER, rgb

Color = tuple[int, int, int]

NIGHT, PANEL, RAISED, RAIL = rgb("night"), rgb("panel"), rgb("raised"), rgb("rail")
HAZE, TICKET, TICKET_EDGE, UNDER = rgb("haze"), rgb("ticket"), rgb("ticket-edge"), rgb("under")
INK_SOFT, SUSPICION, ALERT = rgb("ink-soft"), rgb("suspicion"), rgb("alert")
SLOT = rgb("#0C0F15")
HOVER = rgb("#2F3745")

TRANSPORT = {Transport.TAXI: rgb("taxi"), Transport.BUS: rgb("bus"), Transport.METRO: rgb("metro")}
TRANSPORT_DIM = {t: rgb(f"{t.value.lower()}-dim") for t in Transport}   # Routes you can't take now.
PLAYER = {"mr_x": rgb("mr-x"), "detective_1": rgb("detective-1"),
          "detective_2": rgb("detective-2"), "detective_3": rgb("detective-3")}
PLAYER_INK = {key: rgb(value) for key, value in ON_PLAYER.items()}
PLAYER_SIDE = {"mr_x": rgb("#8B897F"), "detective_1": rgb("#64182F"),
               "detective_2": rgb("#2D4D7F"), "detective_3": rgb("#784512")}
PLAYER_MARK = {"mr_x": "X", "detective_1": "1", "detective_2": "2", "detective_3": "3"}

MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT = 1040, 680
DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT = 1280, 800
MIN_TEXT = 14
WINDOW_TITLE = config.WINDOW_TITLE
FPS = config.FPS

_FACES = {"body": "Barlow-Medium", "bold": "Barlow-SemiBold",
          "sign": "BarlowCondensed-SemiBold", "title": "BarlowCondensed-Bold"}
_fonts: dict[tuple[int, str], pygame.font.Font] = {}
_texts: OrderedDict[tuple, pygame.Surface] = OrderedDict()
_sprites: OrderedDict[tuple, pygame.Surface] = OrderedDict()


def font(size: int, face: str = "body") -> pygame.font.Font:
    """A bundled font, never below the readable minimum."""
    if not pygame.font.get_init():
        clear_caches()
        pygame.font.init()
    key = (max(MIN_TEXT, round(size)), face)
    if key not in _fonts:
        _fonts[key] = pygame.font.Font(str(ASSETS / "fonts" / f"{_FACES[face]}.ttf"), key[0])
    return _fonts[key]


def _remember(cache: OrderedDict, key: tuple, make: Callable[[], pygame.Surface], limit: int) -> pygame.Surface:
    if key in cache:
        cache.move_to_end(key)
        return cache[key]
    cache[key] = made = make()
    if len(cache) > limit:
        cache.popitem(last=False)
    return made


def text(words: str, size: int, face: str, color: Color) -> pygame.Surface:
    return _remember(_texts, (words, size, face, color), lambda: font(size, face).render(words, True, color), 900)


def sprite(key: tuple, size: tuple[int, int], paint: Callable[[pygame.Surface, int], None]) -> pygame.Surface:
    """A small picture drawn at four times its size, then shrunk so its edges are smooth."""
    def make() -> pygame.Surface:
        big = pygame.Surface((size[0] * 4, size[1] * 4), pygame.SRCALPHA)
        paint(big, 4)
        return pygame.transform.smoothscale(big, size)
    return _remember(_sprites, (*key, size), make, 600)


def clear_caches() -> None:
    """Release fonts before `pygame.quit()`, which would leave them dangling."""
    _fonts.clear()
    _texts.clear()
    _sprites.clear()
