"""HTTP server for many concurrent power-up chess games behind a password.

Run (from the repo root), then expose it with a tunnel such as Tailscale
Funnel; see ``server/README.md``:

    PYTHONPATH=. python3 -m server --port 8001

Routes (all but /login need a session cookie; seat tokens travel in the
``X-Seat-Token`` header):

    GET  /                              lobby + board page (web/index.html)
    GET  /login, POST /login, POST /logout
    GET  /api/games                     live games and the allowed players
    POST /api/games                     white, black, seat (white|black|both|none), name
    GET  /api/games/<id>/state?since=N  the game as seen by this seat token
    POST /api/games/<id>/join           color, name
    POST /api/games/<id>/move           from, to (square indices, A1 = 0)
    POST /api/games/<id>/undo           undo / takeback request or accept
    POST /api/games/<id>/resign
"""

from __future__ import annotations

import argparse
import getpass
import html
import ipaddress
import json
import os
import re
import sys
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import powerup_chess as chess
import powerup_chess.svg

from server.auth import COOKIE_NAME, Auth
from server.game import COLORS_BY_NAME, PLAYERS, clean_name
from server.registry import GameRegistry, RegistryFull

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(REPO, "web")
MAX_BODY = 8192
GAME_PATH = re.compile(r"^/api/games/([A-Za-z0-9_-]{1,32})/(state|join|move|undo|resign)$")

# The classic piece graphics are the (open source) Cburnett set that python-chess
# bundles for its SVG rendering.
PIECES = {("w" if color else "b") + chess.piece_symbol(piece_type).upper():
          chess.svg.piece(chess.Piece(piece_type, color))
          for color in chess.COLORS for piece_type in chess.PIECE_TYPES}


def allowed_players(max_bot_depth: int) -> dict[str, str]:
    return {key: label for key, label in PLAYERS.items()
            if not key.startswith("ab") or int(key[2:]) <= max_bot_depth}


def load_page(name: str, **subs: str) -> str:
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        page = f.read()
    for key, value in subs.items():
        page = page.replace(f"__{key}__", value)
    return page


class App:
    """Everything a request handler needs: games, auth, pages."""

    def __init__(self, registry: GameRegistry, auth: Auth | None, players: dict[str, str]) -> None:
        self.registry = registry
        self.auth = auth  # None only in tests
        self.players = players
        self.index_html = load_page("index.html", PIECES=json.dumps(PIECES), PLAYERS=json.dumps(players))
        self.login_html = load_page("login.html")


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "PowerUpChess"
        sys_version = ""

        # --- plumbing -------------------------------------------------------

        def _client_ip(self) -> str:
            peer = self.client_address[0]
            forwarded = self.headers.get("X-Forwarded-For")
            try:
                loopback = ipaddress.ip_address(peer).is_loopback
            except ValueError:
                loopback = False
            if forwarded and loopback:
                # The tunnel on this machine appends the real client address last.
                return forwarded.split(",")[-1].strip()
            return peer

        def _authed(self) -> bool:
            if app.auth is None:
                return True
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie", ""))
            except Exception:
                return False
            morsel = cookie.get(COOKIE_NAME)
            return app.auth.valid_session(morsel.value if morsel else None)

        def _send(self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _html(self, page: str, status: int = 200, headers: dict[str, str] | None = None) -> None:
            self._send(status, page.encode(), "text/html; charset=utf-8", headers)

        def _json(self, payload: dict, status: int = 200) -> None:
            self._send(status, json.dumps(payload).encode(), "application/json")

        def _error(self, status: int, message: str) -> None:
            self._json({"error": message}, status)

        def _redirect(self, location: str, headers: dict[str, str] | None = None) -> None:
            self._send(303, b"", "text/plain", {"Location": location, **(headers or {})})

        def _form(self) -> dict[str, str] | None:
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                self._error(413, "request too large")
                return None
            raw = self.rfile.read(length).decode("utf-8", "replace")
            return {key: values[0] for key, values in parse_qs(raw).items()}

        def _login_page(self, message: str = "", status: int = 200) -> None:
            self._html(app.login_html.replace("__MESSAGE__", html.escape(message)), status)

        def log_message(self, fmt: str, *args: object) -> None:
            pass  # silence per-request logging

        # --- routing --------------------------------------------------------

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path == "/login":
                self._login_page()
                return
            if not self._authed():
                if url.path.startswith("/api/"):
                    self._error(401, "login required")
                else:
                    self._redirect("/login")
                return
            if url.path == "/":
                self._html(app.index_html)
            elif url.path == "/api/games":
                self._json({"games": app.registry.summaries(), "players": app.players})
            elif (m := GAME_PATH.match(url.path)) and m.group(2) == "state":
                game = self._game(m.group(1))
                if game is None:
                    return
                query = parse_qs(url.query)
                try:
                    since = int(query["since"][0]) if "since" in query else None
                except ValueError:
                    since = None
                self._json(game.state_for(self._colors(game), since))
            else:
                self._error(404, "not found")

        def do_POST(self) -> None:
            url = urlsplit(self.path)
            form = self._form()
            if form is None:
                return
            if url.path == "/login":
                self._login(form)
                return
            if url.path == "/logout":
                self._redirect("/login", {"Set-Cookie": f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax"})
                return
            if not self._authed():
                self._error(401, "login required")
                return
            if url.path == "/api/games":
                self._create(form)
                return
            m = GAME_PATH.match(url.path)
            if not m or m.group(2) == "state":
                self._error(404, "not found")
                return
            game = self._game(m.group(1))
            if game is None:
                return
            action = m.group(2)
            if action == "join":
                self._join(game, form)
                return
            colors = self._colors(game)
            if action == "move":
                try:
                    error = game.player_move(int(form["from"]), int(form["to"]), colors)
                except (KeyError, ValueError):
                    self._error(400, "expected from/to")
                    return
            elif action == "undo":
                error = game.undo(colors)
            else:
                error = game.resign(colors)
            self._json(game.state_for(colors, status=error))

        # --- actions --------------------------------------------------------

        def _login(self, form: dict[str, str]) -> None:
            if app.auth is None:
                self._redirect("/")
                return
            ip = self._client_ip()
            if app.auth.blocked(ip):
                self._login_page("Too many failed attempts. Try again in a few minutes.", 429)
                return
            if not app.auth.check_password(form.get("password", ""), ip):
                self._login_page("Wrong password.", 401)
                return
            cookie = (f"{COOKIE_NAME}={app.auth.new_session()}; Path=/; Max-Age={int(app.auth.session_ttl)}; "
                      "HttpOnly; Secure; SameSite=Lax")
            self._redirect("/", {"Set-Cookie": cookie})

        def _game(self, game_id: str):
            game = app.registry.get(game_id)
            if game is None:
                self._error(404, "no such game (it may have ended and been cleared)")
            return game

        def _colors(self, game) -> set:
            return game.seats_for(self.headers.get("X-Seat-Token"))

        def _create(self, form: dict[str, str]) -> None:
            white, black = form.get("white", "human"), form.get("black", "human")
            if white not in app.players or black not in app.players:
                self._error(400, "players must be one of " + ", ".join(app.players))
                return
            seat_name = form.get("seat", "none")
            if seat_name == "both":
                seats = [chess.WHITE, chess.BLACK]
            elif seat_name == "none":
                seats = []
            elif seat_name in COLORS_BY_NAME:
                seats = [COLORS_BY_NAME[seat_name]]
            else:
                self._error(400, "seat must be white, black, both or none")
                return
            players = {chess.WHITE: white, chess.BLACK: black}
            if any(players[color] != "human" for color in seats):
                self._error(400, "you can only play a human colour; pick another seat or watch")
                return
            try:
                game, token = app.registry.create(white, black, seats, clean_name(form.get("name")))
            except RegistryFull as exc:
                self._error(503, str(exc))
                return
            self._json({"id": game.id, "token": token})

        def _join(self, game, form: dict[str, str]) -> None:
            color = COLORS_BY_NAME.get(form.get("color", ""))
            if color is None:
                self._error(400, "color must be white or black")
                return
            existing = self.headers.get("X-Seat-Token") or None
            if existing and not game.seats_for(existing):
                existing = None  # not a token of this game: issue a fresh one
            token = game.claim_seat(color, clean_name(form.get("name")), existing)
            if token is None:
                self._error(409, "that seat is taken or played by a bot")
                return
            self._json({"id": game.id, "token": token})

    return Handler


def reaper(registry: GameRegistry, stop: threading.Event, interval: float = 60) -> None:
    while not stop.wait(interval):
        registry.reap()


def read_password() -> str:
    password = os.environ.get("PUP_PASSWORD", "")
    if password:
        return password
    if not sys.stdin.isatty():
        raise SystemExit("Set PUP_PASSWORD (no terminal to prompt for a password)")
    password = getpass.getpass("Password for the game server: ")
    if getpass.getpass("Repeat it: ") != password:
        raise SystemExit("Passwords differ")
    return password


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m server", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1",
                        help="address to listen on (default 127.0.0.1: only the tunnel can reach it)")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--max-games", type=int, default=20)
    parser.add_argument("--max-bot-depth", type=int, default=4, choices=range(2, 6),
                        help="strongest bot offered (5 is slow)")
    parser.add_argument("--idle-minutes", type=float, default=60, help="clear games idle this long")
    args = parser.parse_args(argv)

    password = read_password()
    if len(password) < 8:
        print("Warning: a password shorter than 8 characters is easy to guess.", file=sys.stderr)
    registry = GameRegistry(args.max_games, args.idle_minutes * 60, args.idle_minutes * 60)
    app = App(registry, Auth(password), allowed_players(args.max_bot_depth))
    server = ThreadingHTTPServer((args.host, args.port), make_handler(app))
    server.daemon_threads = True
    stop = threading.Event()
    threading.Thread(target=reaper, args=(registry, stop), daemon=True).start()
    print(f"Serving on http://{args.host}:{args.port} (Ctrl-C to stop)")
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("Warning: listening beyond this machine; prefer --host 127.0.0.1 behind a tunnel.", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
    return 0
