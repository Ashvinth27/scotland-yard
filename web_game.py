"""Local browser interface for Scotland Yard. Uses the existing game engine."""
import gzip
import hashlib
import json
import secrets
import socketserver
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from src import presentation
from src.core.models import Difficulty, GameMode, Move, Transport
from src.engine.game_controller import GameController

HOST = "127.0.0.1"
MAX_BODY = 4096
RECENT_EVENTS = 8
WEB = Path(__file__).resolve().parent / "web"
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8"),
         "/board.svg": ("board.svg", "image/svg+xml"),
         "/layout.json": ("layout.json", "application/json"),
         "/city.jpg": ("../assets/city.jpg", "image/jpeg"),
         **{f"/fonts/{name}.ttf": (f"../assets/fonts/{name}.ttf", "font/ttf") for name in (
             "Barlow-Regular", "Barlow-Medium", "Barlow-SemiBold",
             "BarlowCondensed-SemiBold", "BarlowCondensed-Bold")}}
# Built once from the module the Pygame version uses, so both always match.
SHARED = {"/theme.css": (presentation.css_variables().encode(), "text/css; charset=utf-8"),
          "/content.json": (json.dumps(presentation.content()).encode(), "application/json")}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
}


class StaleStateError(ValueError):
    """The browser acted on an out-of-date board (e.g. a second open tab)."""


class AITurnError(Exception):
    """The computer player failed. The match is unchanged and can be retried."""


class Session:
    """One match, shared by every tab connected to this local server."""

    def __init__(self):
        self.controller = GameController()
        self.recorder = presentation.MatchRecorder(self.controller)
        self.lock = threading.RLock()
        self.mode = None
        self.difficulty = None
        self.version = 0

    def snapshot(self):
        """Everything the browser may know. Built from the public view only,
        except Mr. X's own position when the human is playing Mr. X."""
        c = self.controller
        if c.state is None:
            return {"started": False, "version": self.version}
        v = c.get_public_view()
        human = not v.is_game_over and c.get_current_player().is_human
        # Only the human playing Mr. X can see his position between reveals.
        x = (c.state.mr_x.position if self.mode == GameMode.HUMAN_MR_X
             else v.revealed_mr_x_position)
        active = v.active_player_id
        tickets = (v.mr_x_tickets if active == "mr_x" else
                   next((d.tickets for d in v.detectives if d.id == active), {}))
        return {"started": True, "version": self.version,
                "mode": self.mode.value, "difficulty": self.difficulty.value,
                "round": v.round_num, "maxRounds": v.max_rounds, "active": active,
                "human": human, "over": v.is_game_over, "winner": v.winner.value if v.winner else None,
                "reason": v.game_over_reason if v.is_game_over else "", "x": x,
                "detectives": [{"id": d.id, "name": d.name, "position": d.position,
                                "tickets": dict(d.tickets)} for d in v.detectives],
                "tickets": dict(tickets), "mrXTickets": dict(v.mr_x_tickets),
                "log": [(r, t.value) for r, t in v.mr_x_log],
                "reveals": list(v.reveal_history),
                "revealRounds": list(c.state.reveal_rounds),
                "events": [presentation.tidy(e) for e in v.event_log[-RECENT_EVENTS:]],
                "suspects": [(n, round(p, 4)) for n, p in presentation.belief(v)],
                "clue": presentation.clue(v),
                "nextReveal": presentation.next_reveal(v, self.mode == GameMode.HUMAN_MR_X),
                "warning": presentation.warning(v, self.mode == GameMode.HUMAN_MR_X),
                "sighting": presentation.sighting(v, c.graph, self.mode == GameMode.HUMAN_MR_X),
                "tip": presentation.tip(v, self.mode == GameMode.HUMAN_MR_X),
                "explain": presentation.explain(v.last_ai_trace, c.graph),
                "recap": self.recorder.recap(),
                "switch": c.get_switchable_detectives(),
                "legal": ({str(n): [t.value for t in ts] for n, ts in
                           c.get_legal_moves_grouped().items()} if human else {})}

    def action(self, endpoint, data):
        if not isinstance(data, dict):
            raise ValueError("Request body must be a JSON object.")
        with self.lock:
            c = self.controller
            if endpoint in ("/api/move", "/api/step", "/api/hint", "/api/select"):
                expected = data.get("version")
                if expected is not None and expected != self.version:
                    raise StaleStateError("The match moved on in another tab. Board refreshed.")
            if endpoint == "/api/hint":
                return presentation.hint(c)   # Advice only: the match does not change.
            if endpoint == "/api/new":
                try:
                    mode, difficulty = GameMode(data.get("mode")), Difficulty(data.get("difficulty"))
                except ValueError:
                    raise ValueError("Choose a valid side and difficulty.") from None
                c.start_new_game(mode, difficulty)
                self.mode, self.difficulty = mode, difficulty
                self.recorder.start()
            elif endpoint == "/api/move":
                if c.state is None or c.state.is_game_over or not c.get_current_player().is_human:
                    raise ValueError("It is not your turn.")
                destination = data.get("destination")
                if type(destination) is not int:  # Rejects bools, floats and strings.
                    raise ValueError("Choose a valid station.")
                try:
                    transport = Transport(data.get("transport"))
                except ValueError:
                    raise ValueError("Choose a Taxi, Bus or Metro ticket.") from None
                ok, _, error = c.try_apply_move(
                    Move(c.get_current_player().id, destination, transport))
                if not ok:
                    raise ValueError(error)
                self.recorder.note()
            elif endpoint == "/api/select":
                if c.state is None:
                    raise ValueError("Start a match first.")
                c.select_detective(data.get("detective"))
            elif endpoint == "/api/step":
                if c.state is None or c.state.is_game_over or c.get_current_player().is_human:
                    raise ValueError("No AI turn is pending.")
                try:
                    c.step_ai_turn()
                except Exception as exc:
                    traceback.print_exc()
                    raise AITurnError("Your opponent got stuck. Nothing was lost.") from exc
                self.recorder.note()
            elif endpoint == "/api/restart":
                if self.mode is None:
                    raise ValueError("Start a match first.")
                c.restart_game()
                self.recorder.start()
            else:
                raise ValueError("Unknown action.")
            self.version += 1
            return self.snapshot()


class AssetCache:
    """Static files with an ETag and gzip copy, reloaded if edited on disk."""

    def __init__(self):
        self._lock = threading.Lock()
        self._entries = {}

    def get(self, name):
        path = WEB / name
        mtime = path.stat().st_mtime_ns
        with self._lock:
            entry = self._entries.get(name)
            if entry is None or entry[0] != mtime:
                raw = path.read_bytes()
                etag = f'"{hashlib.sha256(raw).hexdigest()[:20]}"'
                entry = (mtime, raw, gzip.compress(raw, 6, mtime=0), etag)
                self._entries[name] = entry
            return entry[1:]


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer.server_bind() does a reverse-DNS lookup of the host name,
        # which can stall start-up for many seconds. We only serve loopback.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def make_server(port=0, session=None):
    """Build (without running) the loopback-only game server."""
    session = session or Session()
    token = secrets.token_urlsafe(24)
    assets = AssetCache()

    class Handler(BaseHTTPRequestHandler):
        timeout = 20

        def send(self, status, content, mime, extra=None):
            self.send_response(status)
            headers = {"Content-Type": mime, "Content-Length": str(len(content)),
                       "Cache-Control": "no-store", **SECURITY_HEADERS, **(extra or {})}
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(content)

        def json(self, status, value):
            self.send(status, json.dumps(value).encode(), "application/json")

        def trusted(self):
            """Reject other sites, including DNS names re-pointed at 127.0.0.1."""
            hosts = {f"{name}:{self.server.server_port}" for name in (HOST, "localhost")}
            origin = self.headers.get("Origin")
            if self.headers.get("Host") in hosts and (
                    origin is None or origin in {f"http://{h}" for h in hosts}):
                return True
            self.json(403, {"error": "This game only accepts local requests."})
            return False

        def do_GET(self):
            if not self.trusted():
                return
            route = urlsplit(self.path).path
            if route == "/api/state":
                with session.lock:
                    state = session.snapshot()
                self.json(200, state)
            elif route == "/":
                page = (WEB / "index.html").read_bytes()
                self.send(200, page.replace(b"__SESSION_TOKEN__", token.encode()), FILES["/"][1])
            elif route in SHARED:
                self.send(200, *SHARED[route])
            elif route in FILES:
                name, mime = FILES[route]
                raw, packed, etag = assets.get(name)
                extra = {"ETag": etag, "Cache-Control": "no-cache", "Vary": "Accept-Encoding"}
                if self.headers.get("If-None-Match") == etag:
                    self.send(304, b"", mime, extra)
                elif "gzip" in self.headers.get("Accept-Encoding", ""):
                    self.send(200, packed, mime, {**extra, "Content-Encoding": "gzip"})
                else:
                    self.send(200, raw, mime, extra)
            else:
                self.json(404, {"error": "Not found"})

        do_HEAD = do_GET

        def do_POST(self):
            if not self.trusted():
                return
            supplied = self.headers.get("X-Game-Token", "").encode("utf-8", "replace")
            if not secrets.compare_digest(supplied, token.encode()):
                self.json(403, {"error": "The game was restarted. Reload this page."})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 <= size <= MAX_BODY:
                    raise ValueError("Invalid request size")
                data = json.loads(self.rfile.read(size) or b"{}")
                result = session.action(urlsplit(self.path).path, data)
            except StaleStateError as exc:
                with session.lock:
                    state = session.snapshot()
                self.json(409, {"error": str(exc), "state": state})
            except AITurnError as exc:
                self.json(500, {"error": str(exc)})
            except (ValueError, KeyError, TypeError, RuntimeError) as exc:
                self.json(400, {"error": str(exc)})
            except Exception:  # Keep serving, and never send internals to the page.
                traceback.print_exc()
                self.json(500, {"error": "The game hit an unexpected problem."})
            else:
                self.json(200, result)

        def log_message(self, *_):
            pass

    return LocalServer((HOST, port), Handler)


def serve(port=0, open_browser=True):
    try:
        server = make_server(port)
    except (OSError, OverflowError) as exc:
        raise SystemExit(f"Could not start on port {port}: {exc}\nTry another --port.") from None
    url = f"http://{HOST}:{server.server_port}/"
    print(f"Scotland Yard is running at {url}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    if open_browser:
        threading.Timer(.35, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
