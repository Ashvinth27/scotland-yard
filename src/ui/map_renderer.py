"""The night map: board picture, stations, routes, player pieces, zoom and pan."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pygame

from src.core.graph import CityGraph
from src.core.models import Transport
from src.presentation import ASSETS, MAX_RINGS, short_name
from src.ui import theme
from src.ui.scene import Scene
from src.ui.widgets import Button, draw_text, icon, stroke

BOARD_W, BOARD_H = 1152, 864
MAX_ZOOM = 4.0
GLIDE_MS = 450
# The browser map uses the same file, so both versions agree on every position.
LAYOUT = json.loads((Path(__file__).resolve().parents[2] / "web" / "layout.json").read_text(encoding="utf-8"))


def _curve(path: str, steps: int = 18) -> list[tuple[float, float]]:
    """Points along a layout route, which is always `Mx yQx y x y`."""
    start, bend = path[1:].split("Q")
    x0, y0 = map(float, start.split())
    x1, y1, x2, y2 = map(float, bend.split())
    return [((1 - t) ** 2 * x0 + 2 * t * (1 - t) * x1 + t * t * x2,
             (1 - t) ** 2 * y0 + 2 * t * (1 - t) * y1 + t * t * y2)
            for t in (i / steps for i in range(steps + 1))]


class MapRenderer:
    """Draws the board and translates between the window and the stations."""

    def __init__(self, graph: CityGraph) -> None:
        self.graph = graph
        self.stations = {int(k): (n["x"], n["y"]) for k, n in LAYOUT["nodes"].items()}
        self.routes = [(e["u"], e["v"], Transport(e["transport"]), _curve(e["d"])) for e in LAYOUT["edges"]]
        self.networks: dict[int, tuple[Transport, ...]] = {
            i: tuple(t for t in Transport if any(t == r[2] and i in r[:2] for r in self.routes)) for i in self.stations}
        self.rect = pygame.Rect(0, 0, BOARD_W, BOARD_H)
        self.zoom = 1.0
        self.centre = (BOARD_W / 2, BOARD_H / 2)
        self.floating_buttons: list[Button] = []
        self.calm = False
        self._board: pygame.Surface | None = None
        self._network: tuple[frozenset, pygame.Surface] | None = None
        self._base: tuple[tuple, pygame.Surface] | None = None
        self._overlay: tuple[tuple, pygame.Surface] | None = None
        self._pieces: dict[str, tuple[tuple[float, float], tuple[float, float], int]] = {}

    # ---------------------------------------------------------------- view --
    @property
    def scale(self) -> float:
        return min(self.rect.width / BOARD_W, self.rect.height / BOARD_H) * self.zoom

    def update_layout(self, rect: pygame.Rect) -> None:
        self.rect = pygame.Rect(rect)
        self._clamp()

    def _clamp(self) -> None:
        self.zoom = max(1.0, min(MAX_ZOOM, self.zoom))
        spots = []
        for value, size, room in ((self.centre[0], BOARD_W, self.rect.width), (self.centre[1], BOARD_H, self.rect.height)):
            half = room / self.scale / 2
            spots.append(size / 2 if half * 2 >= size else max(half, min(size - half, value)))
        self.centre = (spots[0], spots[1])

    def zoom_by(self, factor: float, about: tuple[int, int] | None = None) -> None:
        about = about or self.rect.center
        fixed = self.to_board(about)
        self.zoom *= factor
        self._clamp()
        now = self.to_board(about)
        self.centre = (self.centre[0] + fixed[0] - now[0], self.centre[1] + fixed[1] - now[1])
        self._clamp()

    def pan(self, dx: int, dy: int) -> None:
        self.centre = (self.centre[0] - dx / self.scale, self.centre[1] - dy / self.scale)
        self._clamp()

    def fit(self) -> None:
        self.zoom, self.centre = 1.0, (BOARD_W / 2, BOARD_H / 2)

    def focus(self, station: int) -> None:
        self.zoom, self.centre = 2.0, self.stations[station]
        self._clamp()

    def to_screen(self, point: tuple[float, float]) -> tuple[float, float]:
        k = self.scale
        return (self.rect.centerx + (point[0] - self.centre[0]) * k, self.rect.centery + (point[1] - self.centre[1]) * k)

    def to_board(self, pos: tuple[int, int]) -> tuple[float, float]:
        k = self.scale
        return ((pos[0] - self.rect.centerx) / k + self.centre[0], (pos[1] - self.rect.centery) / k + self.centre[1])

    def get_node_screen_pos(self, node_id: int) -> tuple[int, int]:
        x, y = self.to_screen(self.stations[node_id])
        return round(x), round(y)

    def hit_test(self, pos: tuple[int, int]) -> int | None:
        if not self.rect.collidepoint(pos) or any(b.contains(pos) for b in self.floating_buttons):
            return None
        near = min(self.stations, key=lambda i: math.dist(self.to_screen(self.stations[i]), pos))
        return near if math.dist(self.to_screen(self.stations[near]), pos) <= max(17, 22 * self.scale) else None

    def handle_floating_click(self, pos: tuple[int, int]) -> str | None:
        return next((b.action_id for b in self.floating_buttons if b.contains(pos)), None)

    def reset_motion(self) -> None:
        self._pieces.clear()

    # ------------------------------------------------------------- drawing --
    def draw(self, surface: pygame.Surface, rect: pygame.Rect, scene: Scene, *, selected: int | None = None,
             transport: Transport | None = None, hidden: frozenset = frozenset(), suspects: bool = True,
             preview: int | None = None, focused_round: int | None = None, replay: int | None = None, ping: bool = False,
             picker: bool = False, mouse_pos: tuple[int, int] = (-1, -1)) -> None:
        self.update_layout(rect)
        pygame.draw.rect(surface, theme.rgb("#05070A"), rect.move(0, 7), border_radius=4)
        pygame.draw.rect(surface, theme.rgb("#2A313D"), rect.move(0, 6), border_radius=4)
        before = surface.get_clip()
        surface.set_clip(rect)
        surface.blit(self._background(hidden), rect)
        recap = scene.recap if replay is not None else None
        self._draw_overlay(surface, scene, selected, transport, recap, replay)
        self._draw_stations(surface, hidden, scene.legal)
        now = pygame.time.get_ticks()
        beat = 0 if self.calm else math.sin(now / 1800 * math.tau) * .5 + .5
        for station in scene.legal:
            chosen = station == selected
            radius, width = (30, 8) if chosen else (25, 7 if station == preview else 4 + 2 * beat)
            self._ring(surface, station, radius, width, theme.TICKET)
        if recap:
            self._draw_visits(surface, scene, recap, replay or 0)
        else:
            # Before the first sighting nearly every station qualifies, which says nothing.
            if suspects and len(scene.suspects) <= MAX_RINGS and not scene.view.is_game_over:
                self._draw_suspects(surface, scene)
            self._draw_sightings(surface, scene, focused_round)
            if ping and not self.calm:
                for late in (0, .5):   # Rings spreading from the newest sighting.
                    t = (now / 1500 + late) % 1
                    self._ring(surface, scene.view.reveal_history[-1][1], round(24 + 76 * t), 7, theme.TICKET, round(5 * (1 - t)) * 51)
        self._draw_pieces(surface, scene, recap, replay, now, beat)
        self.floating_buttons = []
        if picker:
            self._draw_picker(surface, scene, selected, mouse_pos)
        self._draw_tooltip(surface, scene, suspects, mouse_pos)
        surface.set_clip(before)

    def _printed(self, hidden: frozenset) -> pygame.Surface:
        """The board picture with every visible route drawn dull on it."""
        if self._board is None:
            self._board = pygame.image.load(str(ASSETS / "board.jpg"))
            if pygame.display.get_surface() is not None:
                self._board = self._board.convert()
        if self._network is None or self._network[0] != hidden:
            sheet = self._board.copy()
            k = sheet.get_width() / BOARD_W
            lines = [([(x * k, y * k) for x, y in r[3]], r[2]) for r in self.routes if r[2] not in hidden]
            for points, _ in lines:
                stroke(sheet, points, 7.5 * k, theme.NIGHT)
            for points, kind in lines:
                self._line(sheet, points, 3.4 * k, theme.TRANSPORT_DIM[kind], kind, k)
            self._network = (hidden, sheet)
        return self._network[1]

    @staticmethod
    def _line(surface, points, width: float, color, kind: Transport, k: float) -> None:
        """One route. The metro has dots, so it never depends on colour alone."""
        stroke(surface, points, width, color)
        if kind == Transport.METRO:
            travelled, due = 0.0, 0.0
            for (ax, ay), (bx, by) in zip(points, points[1:]):
                length = math.dist((ax, ay), (bx, by))
                while due <= travelled + length and length:
                    t = (due - travelled) / length
                    pygame.draw.circle(surface, theme.NIGHT, (ax + (bx - ax) * t, ay + (by - ay) * t), max(1, .9 * k))
                    due += 7 * k
                travelled += length

    def _background(self, hidden: frozenset) -> pygame.Surface:
        key = (self.rect.size, self.zoom, self.centre, hidden)
        if self._base and self._base[0] == key:
            return self._base[1]
        board = self._printed(hidden)
        layer = pygame.Surface(self.rect.size)
        layer.fill(theme.UNDER)
        k, detail = self.scale, board.get_width() / BOARD_W
        x0, y0 = self.to_board(self.rect.topleft)
        x1, y1 = self.to_board(self.rect.bottomright)
        seen = pygame.Rect(round(max(0, x0) * detail), round(max(0, y0) * detail), 0, 0)
        seen.width = round(min(BOARD_W, x1) * detail) - seen.x
        seen.height = round(min(BOARD_H, y1) * detail) - seen.y
        size = (round(seen.width / detail * k), round(seen.height / detail * k))
        at = (round((seen.x / detail - x0) * k), round((seen.y / detail - y0) * k))
        layer.blit(pygame.transform.smoothscale(board.subsurface(seen), size), at)
        self._base = (key, layer)
        return layer

    def _place(self, points, k: float) -> list[tuple[float, float]]:
        x0, y0 = self.to_board(self.rect.topleft)
        return [((x - x0) * k, (y - y0) * k) for x, y in points]

    def _draw_overlay(self, surface, scene, selected, transport, recap, replay) -> None:
        """The rides you can take now, or Mr. X's route once the match has ended."""
        rides, trail = [], []
        if recap:
            frames = recap["rounds"]
            for a, b in zip(frames, frames[1:(replay or 0) + 1]):
                trail += [r for r in self.routes if r[2].value == b["transport"] and {a["x"], b["x"]} == set(r[:2])][:1]
        elif scene.legal:
            here = scene.position_of(scene.view.active_player_id)
            rides = [(v if u == here else u, kind, points) for u, v, kind, points in self.routes
                     if here in (u, v) and kind in scene.legal.get(v if u == here else u, ())]
        if not rides and not trail:
            return
        key = (tuple(r[:2] for r in rides), selected, transport, len(trail), id(recap), self.rect.size, self.zoom, self.centre)
        if not self._overlay or self._overlay[0] != key:
            # Drawn at double size for smooth edges.
            big = pygame.Surface((self.rect.width * 2, self.rect.height * 2), pygame.SRCALPHA)
            k = self.scale * 2
            for width, color in ((15, theme.NIGHT), (9, theme.TICKET)):
                for r in trail:
                    stroke(big, self._place(r[3], k), width * k, color)
            for _, _, points in rides:
                stroke(big, self._place(points, k), 9 * k, theme.NIGHT)
            for station, kind, points in rides:
                if station == selected and transport in (None, kind):
                    stroke(big, self._place(points, k), 17 * k, (*theme.TICKET, 150))
            for _, kind, points in rides:
                self._line(big, self._place(points, k), 5 * k, theme.TRANSPORT[kind], kind, k)
            self._overlay = (key, pygame.transform.smoothscale(big, self.rect.size))
        surface.blit(self._overlay[1], self.rect)

    def _draw_stations(self, surface: pygame.Surface, hidden: frozenset, legal: dict) -> None:
        r = max(12.5, 14.4 * self.scale)
        for station, nets in self.networks.items():
            x, y = self.to_screen(self.stations[station])
            if not self.rect.inflate(60, 60).collidepoint(x, y):
                continue
            # While you choose, only the stations you can reach stand out.
            near = station in legal
            dim = 97 if hidden.issuperset(nets) else 153 if legal and not near else 255
            size = r * 1.25 if near else r
            art = self._station(nets, round(size * 2) / 2, dim)
            surface.blit(art, art.get_rect(center=(round(x), round(y))))
            label = theme.text(str(station), max(14, round(size * .92)), "title", theme.NIGHT)
            surface.blit(label, label.get_rect(center=(round(x), round(y))))

    @staticmethod
    def _station(nets: tuple[Transport, ...], r: float, alpha: int) -> pygame.Surface:
        def paint(big: pygame.Surface, z: int) -> None:
            c, k = big.get_width() / 2, r * z / 14.4
            pygame.draw.circle(big, (5, 7, 10, 150), (c + 2 * k, c + 5 * k), 15.5 * k)
            pygame.draw.circle(big, theme.rgb("#5C6472"), (c, c + 2.6 * k), 14.4 * k)
            pygame.draw.circle(big, theme.UNDER, (c, c), 14.4 * k)
            for i, net in enumerate(nets):   # One arc per network shows where you can change.
                a0, a1 = (math.tau * (i + s) / len(nets) - math.pi / 2 for s in (0, 1))
                arc = [(c + 14 * k * math.cos(a0 + (a1 - a0) * t / 40), c + 14 * k * math.sin(a0 + (a1 - a0) * t / 40)) for t in range(41)]
                pygame.draw.polygon(big, theme.TRANSPORT[net], [(c, c), *arc])
            pygame.draw.circle(big, theme.TICKET, (c, c), 10.6 * k)
            if alpha < 255:
                big.fill((255, 255, 255, alpha), special_flags=pygame.BLEND_RGBA_MULT)
        side = math.ceil(r * 3)
        return theme.sprite(("station", nets, r, alpha), (side, side), paint)

    def _ring(self, surface, station: int, radius: float, width: float, color, alpha: int = 255, dashed: bool = False) -> None:
        k = max(.85, self.scale)
        radius, width = round(radius * k * 2) / 2, round(width * k * 2) / 2

        def paint(big: pygame.Surface, z: int) -> None:
            c = big.get_width() / 2
            if dashed:
                for i in range(12):
                    points = [(c + radius * z * math.cos(a), c + radius * z * math.sin(a))
                              for a in (math.tau * (i + t / 10) / 12 for t in range(7))]
                    pygame.draw.lines(big, (*color, alpha), False, points, max(1, round(width * z)))
            else:
                pygame.draw.circle(big, (*color, alpha), (c, c), (radius + width / 2) * z, max(1, round(width * z)))
        side = math.ceil(radius * 2 + width + 4)
        art = theme.sprite(("ring", radius, width, color, alpha, dashed), (side, side), paint)
        surface.blit(art, art.get_rect(center=self.get_node_screen_pos(station)))

    def _tag(self, surface, station: int, words: str, offset: float, fill, ink, border=None) -> None:
        label = theme.text(words, 15, "title", ink)
        x, y = self.get_node_screen_pos(station)
        away = offset * max(.85, self.scale)
        box = pygame.Rect(0, 0, label.get_width() + 12, 19)
        box.center = (x, round(y + away))
        if box.top < self.rect.top + 2 or box.bottom > self.rect.bottom - 2:
            box.centery = round(y - away)
        if self.rect.collidepoint(x, y):
            box.clamp_ip(self.rect.inflate(-8, -4))
        pygame.draw.rect(surface, fill, box, border_radius=3)
        if border:
            pygame.draw.rect(surface, border, box, 1, border_radius=3)
        surface.blit(label, label.get_rect(center=box.center))

    def _draw_visits(self, surface, scene: Scene, recap: dict, replay: int) -> None:
        seen = {r for r, _ in scene.view.reveal_history}
        visits: dict[int, list[int]] = {}
        for frame in recap["rounds"][:replay + 1]:
            visits.setdefault(frame["x"], []).append(frame["round"])
        for station, rounds in visits.items():
            fact = any(r in seen for r in rounds)
            self._tag(surface, station, ", ".join(str(r) if r else "Start" for r in rounds), -42,
                      theme.TICKET if fact else theme.NIGHT, theme.NIGHT if fact else theme.TICKET,
                      None if fact else theme.TICKET)

    def _draw_sightings(self, surface, scene: Scene, focused: int | None) -> None:
        spots: dict[int, list[int]] = {}
        for round_, station in scene.view.reveal_history:
            spots.setdefault(station, []).append(round_)
        for station, rounds in spots.items():
            hot = focused in rounds
            self._ring(surface, station, 19, 6 if hot else 3, theme.TICKET, dashed=not hot)
            self._tag(surface, station, "Round " + ", ".join(map(str, rounds)), 30, theme.TICKET, theme.NIGHT)

    def _draw_suspects(self, surface, scene: Scene) -> None:
        for station, chance in scene.suspects:
            size = min(chance, .5)
            radius = 20 + size * 18
            self._ring(surface, station, radius, 4 + size * 12, theme.SUSPICION, 215)
            if chance >= .05:
                self._tag(surface, station, f"{chance:.0%}", -(radius + 11), theme.SUSPICION, theme.NIGHT)

    def _draw_pieces(self, surface, scene: Scene, recap, replay, now: int, beat: float) -> None:
        people: list[tuple[str, int]] = []
        if recap:
            frame = recap["rounds"][replay or 0]
            people = [("mr_x", frame["x"])] + [(f"detective_{i + 1}", p) for i, p in enumerate(frame["detectives"])]
        else:
            if scene.mr_x_pos is not None:
                people.append(("mr_x", scene.mr_x_pos))
            people += [(d.id, d.position) for d in scene.view.detectives]
        for gone in set(self._pieces) - {p for p, _ in people}:
            del self._pieces[gone]
        k = max(.85, min(1.7, self.scale))
        for player, station in people:
            # Share the station on an arrest, so neither piece hides the other.
            together = [p for p, s in people if s == station]
            x, y = self.stations[station]
            goal = (x + (together.index(player) - (len(together) - 1) / 2) * 38, y)
            start, target, since = self._pieces.get(player, (goal, goal, -GLIDE_MS))
            t = 1.0 if self.calm else min(1.0, (now - since) / GLIDE_MS)
            eased = 1 - (1 - t) ** 3
            place = (start[0] + (target[0] - start[0]) * eased, start[1] + (target[1] - start[1]) * eased)
            if target != goal:
                self._pieces[player] = (place, goal, now)
                t = 0.0 if not self.calm else 1.0
                place = goal if self.calm else place
            else:
                self._pieces[player] = (start, target, since)
            sx, sy = self.to_screen(place)
            lift = (8 + 14 * math.sin(math.pi * t) * (t < 1)) * k
            if not scene.view.is_game_over and player == scene.view.active_player_id and t >= 1:
                self._ring(surface, station, 27, 3 + 2 * beat, theme.TICKET)
            elif player in scene.switch:   # Click to move this detective instead.
                self._ring(surface, station, 27, 3, theme.PLAYER[player])
            self._blit_piece(surface, player, (sx, sy), lift, k)

    @staticmethod
    def _blit_piece(surface, player: str, at: tuple[float, float], lift: float, k: float) -> None:
        size = math.ceil(46 * k)

        def shade(big: pygame.Surface, z: int) -> None:
            pygame.draw.ellipse(big, (5, 7, 10, 150), big.get_rect().inflate(-6 * z * k, -10 * z * k))

        def body(big: pygame.Surface, z: int) -> None:
            u, c = z * k, big.get_width() / 2
            top = 21 * u
            side = theme.PLAYER_SIDE[player]
            pygame.draw.circle(big, theme.NIGHT, (c, top + 11 * u), 19 * u)
            pygame.draw.circle(big, side, (c, top + 11 * u), 18 * u)
            pygame.draw.rect(big, side, pygame.Rect(c - 18 * u, top, 36 * u, 11 * u))
            pygame.draw.circle(big, theme.TICKET, (c, top), 18 * u)
            pygame.draw.circle(big, theme.PLAYER[player], (c, top), 15 * u)
            glint = [(c + 13 * u * math.cos(a * math.pi / 180), top + 13 * u * math.sin(a * math.pi / 180)) for a in range(195, 346, 10)]
            color = [round(v + (255 - v) * .45) for v in theme.PLAYER[player]]
            pygame.draw.lines(big, color, False, glint, max(1, round(1.8 * u)))
            mark = theme.font(20 * u, "title").render(theme.PLAYER_MARK[player], True, theme.PLAYER_INK[player])
            big.blit(mark, mark.get_rect(center=(c, top)))
        shadow = theme.sprite(("shadow", round(k, 3)), (size, size), shade)
        surface.blit(shadow, shadow.get_rect(center=(round(at[0] + 7 * k), round(at[1] + 8 * k))))
        art = theme.sprite(("token", player, round(k, 3)), (size, math.ceil(54 * k)), body)
        surface.blit(art, (round(at[0] - size / 2), round(at[1] - 21 * k - lift)))

    # ------------------------------------------------------------- popups --
    def _draw_picker(self, surface, scene: Scene, selected: int | None, mouse_pos) -> None:
        """Ticket choice beside a station that more than one network reaches."""
        rides = scene.legal.get(selected, []) if selected is not None else []
        if len(rides) < 2:
            return
        x, y = self.get_node_screen_pos(selected)
        box = pygame.Rect(0, 0, 86 * len(rides) + 10, 58)
        box.midbottom = (x, y - 34)
        if box.top < self.rect.top:
            box.midtop = (x, y + 34)
        box.clamp_ip(self.rect.inflate(-12, -12))
        pygame.draw.rect(surface, theme.PANEL, box, border_radius=4)
        pygame.draw.rect(surface, theme.TICKET, box, 1, border_radius=4)
        for i, ride in enumerate(rides):
            button = Button(pygame.Rect(box.x + 7 + i * 86, box.y + 7, 82, 40), "", f"pick_transport:{ride.value}")
            button.draw(surface, mouse_pos)
            picture = icon(ride, 20)
            surface.blit(picture, picture.get_rect(midleft=(button.rect.x + 9, button.rect.centery)))
            draw_text(surface, ride.value.title(), 15, theme.TICKET, (button.rect.x + 34, button.rect.centery), "bold", "midleft")
            self.floating_buttons.append(button)

    def _draw_tooltip(self, surface, scene: Scene, suspects: bool, mouse_pos) -> None:
        station = self.hit_test(mouse_pos)
        if station is None or self.floating_buttons:
            return
        node = self.graph.get_node(station)
        rides = scene.legal.get(station)
        swap = next((d.name for d in scene.view.detectives if d.id in scene.switch and d.position == station), None)
        note = f"Click to move {short_name(swap)}" if swap else "Click to choose" if rides else node.district
        chance = dict(scene.suspects).get(station) if suspects and not scene.view.is_game_over else None
        if chance:
            note += f", {max(.01, chance):.0%} suspected"
        nets = rides or self.networks[station]
        title = theme.text(f"{station} {node.name}", 19, "title", theme.TICKET)
        body = theme.text(note, 14, "body", theme.HAZE)
        width = max(title.get_width(), body.get_width() + 22 * len(nets) + 2) + 24
        x, y = self.get_node_screen_pos(station)
        box = pygame.Rect(x + 24, y - 66, width, 56)
        if box.right > self.rect.right - 6:
            box.right = x - 24
        box.clamp_ip(self.rect.inflate(-12, -12))
        pygame.draw.rect(surface, theme.PANEL, box, border_radius=4)
        pygame.draw.rect(surface, theme.RAIL, box, 1, border_radius=4)
        surface.blit(title, (box.x + 12, box.y + 5))
        for i, net in enumerate(nets):
            surface.blit(icon(net, 17), (box.x + 12 + i * 22, box.y + 31))
        surface.blit(body, (box.x + 14 + 22 * len(nets), box.y + 31))
