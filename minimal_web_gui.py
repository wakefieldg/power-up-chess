"""A minimal web GUI for power-up chess.

Run (from the repo root):
    python3 minimal_web_gui.py
    python3 minimal_web_gui.py --port 8001 --black ab2

Each side is played by a human or by one of the baseline bots from
the bots package: ``random``, ``greedy`` (one move deep) or ``ab2``..``ab5``
(depth-2..5 alpha-beta, searched by the C engine in engine/). Pick the players for each game with the White/Black selectors
on the page (or --white/--black for the first game); bot vs bot works too.

Then open http://localhost:8001 in a browser. Works on headless machines;
uses only the Python standard library plus this repo. The game logic is
shared with the multi-game, password-protected server (``python3 -m server``).
"""

from __future__ import annotations

import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import powerup_chess as chess
import powerup_chess.svg

from server.game import PLAYERS, Game

# This page sits at both boards: every human seat is the viewer's.
ALL = {chess.WHITE, chess.BLACK}

HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Power-Up Chess</title>
<style>
  body { font-family: sans-serif; background: #222; color: #eee;
         display: flex; flex-direction: column; align-items: center; }
  #board { display: grid; grid-template-columns: repeat(8, 64px);
           grid-template-rows: repeat(8, 64px); border: 4px solid #444; }
  .sq, #board > div { display: flex; align-items: center; justify-content: center;
        cursor: pointer; user-select: none; line-height: 1; }
  .light { background: #f0d9b5; } .dark { background: #b58863; }
  .hl { outline: 4px solid #699 inset; }
  .dot::after { content: "";
        width: 28px; height: 28px; border-radius: 50%;
        background: rgba(60, 200, 60, 0.45);
        position: absolute; }
  .capture.dot::after { width: 56px; height: 56px; border-radius: 50%;
        background: none; border: 6px solid rgba(60, 200, 60, 0.45); box-sizing: border-box; }
  .teleport::after { content: "";
        width: 18px; height: 18px; border-radius: 50%;
        background: rgba(80, 120, 255, 0.85); position: absolute; z-index: 2; }
  .jump::after { content: "";
        width: 18px; height: 18px; border-radius: 50%;
        background: rgba(170, 60, 220, 0.85); position: absolute; z-index: 2; }
  #board > div { position: relative; }
  #board svg { width: 56px; height: 56px; pointer-events: none; }
  #main { display: flex; align-items: flex-start; gap: 16px; }
  #side { width: 150px; margin-top: 4px; font-size: 14px; }
  #side h3 { margin: 0 0 8px; font-size: 14px; font-weight: normal; color: #aaa; }
  .blastrow { display: flex; align-items: center; gap: 8px; margin: 6px 0; opacity: 0.35; }
  .blastrow.available { opacity: 1; }
  .blastrow svg { width: 36px; height: 36px; background: #f0d9b5; border-radius: 6px; }
  .blastrow .tag { font-size: 12px; color: #aaa; }
  .blastrow.available .tag { color: #7d7; }
  #side .hint { margin-top: 10px; font-size: 12px; color: #888; }
  #status { margin: 12px; font-size: 20px; }
  button { margin: 4px; padding: 6px 14px; font-size: 16px; }
  #players { margin-top: 12px; font-size: 15px; }
  #players select { font-size: 15px; padding: 3px; margin: 0 4px; }
  .rules { margin: 12px; width: 560px; max-width: 95vw; font-size: 14px; line-height: 1.4; color: #ccc; }
  .rules summary { cursor: pointer; font-size: 16px; color: #eee; }
  .rules li { margin-bottom: 5px; }
  #transcript { margin: 12px; width: 560px; max-width: 95vw; height: 220px;
        font-family: monospace; font-size: 13px; }
</style>
</head>
<body>
<div id="players">
  White: <select id="white"></select>
  <button onclick="swapPlayers()" title="Swap sides">&#8644;</button>
  Black: <select id="black"></select>
  <button onclick="reset()">New game</button>
</div>
<div id="status"></div>
<div id="main">
  <div id="board"></div>
  <div id="side">
    <h3>King blast</h3>
    <div class="blastrow" id="blast-w"></div>
    <div class="blastrow" id="blast-b"></div>
    <div class="hint">Once per game: click your king, then click it again to blast every adjacent piece.</div>
  </div>
</div>
<div>
  <button onclick="undo()">Undo</button>
  <button onclick="copyTranscript()">Copy transcript</button>
</div>
__RULES__
<textarea id="transcript" readonly spellcheck="false"></textarea>
<script>
const PIECES = __PIECES__;
const PLAYERS = __PLAYERS__;
let selected = null;
let current = null;      // last state received from the server
let pollTimer = null;

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/x-www-form-urlencoded"},
    body: new URLSearchParams(body).toString()});
  return res.json();
}

async function click(square) {
  if (!current || !current.human_to_move) return;  // a bot is to move
  if (selected === null) {
    const state = await api("/api/state");
    if (!state.human_to_move) { render(state); return; }
    if (state.moves[square] && state.squares[squaresToIdx(square)]) selected = square;
    render(state, selected, state.moves[selected] || []);
  } else if (square === selected) {
    // Clicking the selected king on its own square again fires the blast;
    // clicking the selected teleporting rook (or the jumping knight)
    // declines the teleport (or the rest of the multi-jump).
    const state = await api("/api/move", {from: selected, to: selected});
    selected = null;
    render(state);
  } else {
    const state = await api("/api/move", {from: selected, to: square});
    selected = null;
    render(state);
  }
}

function squaresToIdx(sq) {
  const file = sq % 8, rank = Math.floor(sq / 8);
  return (7 - rank) * 8 + file;
}

function render(state, hl = null, targets = []) {
  current = state;
  const targetsSet = new Set(targets);
  const board = document.getElementById("board");
  board.innerHTML = "";
  board.style.cursor = state.human_to_move ? "pointer" : "default";
  state.squares.forEach((cell, i) => {
    const row = Math.floor(i / 8), col = i % 8;
    const square = col + 8 * (7 - row);  // python-chess square index (A1 = 0)
    const div = document.createElement("div");
    div.className = ((row + col) % 2 === 0 ? "light" : "dark")
      + (hl === square ? " hl" : "")
      + (targetsSet.has(square) ? (cell ? " capture dot" : " dot") : "")
      + (state.teleport === square ? " teleport" : "")
      + (state.knight_jump === square ? " jump" : "");
    if (cell) div.innerHTML = PIECES[cell[0] + cell[1].toUpperCase()];
    div.onclick = () => click(square);
    board.appendChild(div);
  });
  document.getElementById("status").textContent = state.status;
  for (const [color, key] of [["w", "white"], ["b", "black"]]) {
    const row = document.getElementById("blast-" + color);
    const available = state.blast_available[key];
    row.className = "blastrow" + (available ? " available" : "");
    row.innerHTML = PIECES[color + "K"]
      + `<div>${key[0].toUpperCase() + key.slice(1)}<br><span class="tag">${available ? "available" : "used"}</span></div>`;
  }
  const box = document.getElementById("transcript");
  const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 5;
  box.value = state.transcript;
  if (atBottom) box.scrollTop = box.scrollHeight;
  // While a bot is to move, poll until its move arrives.
  clearTimeout(pollTimer);
  if (state.bot_pending) pollTimer = setTimeout(async () => render(await api("/api/state")), 300);
}

async function copyTranscript() {
  const box = document.getElementById("transcript");
  try {
    await navigator.clipboard.writeText(box.value);
  } catch (e) {
    box.select();
    document.execCommand("copy");
  }
  document.getElementById("status").textContent = "Transcript copied";
}

function setupSelectors(players) {
  for (const color of ["white", "black"]) {
    const sel = document.getElementById(color);
    sel.innerHTML = Object.entries(PLAYERS)
      .map(([key, label]) => `<option value="${key}">${label}</option>`).join("");
    sel.value = players[color];
  }
}

function swapPlayers() {
  const w = document.getElementById("white"), b = document.getElementById("black");
  [w.value, b.value] = [b.value, w.value];
}

async function reset() {
  selected = null;
  render(await api("/api/reset", {white: document.getElementById("white").value,
                                  black: document.getElementById("black").value}));
}
async function undo() {
  const state = await api("/api/undo", {});  // POST (a GET used to 404 silently)
  selected = null;
  render(state);
}

api("/api/state").then(state => { setupSelectors(state.players); render(state); });
</script>
</body>
</html>"""


# The classic piece graphics are the (open source) Cburnett set that python-chess
# bundles for its SVG rendering.
HTML = HTML.replace("__PIECES__", json.dumps({
    ("w" if color else "b") + chess.piece_symbol(piece_type).upper():
        chess.svg.piece(chess.Piece(piece_type, color))
    for color in chess.COLORS for piece_type in chess.PIECE_TYPES
})).replace("__PLAYERS__", json.dumps(PLAYERS))

# The rules summary is shared with the multi-game server's page.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "rules.html"), encoding="utf-8") as _f:
    HTML = HTML.replace("__RULES__", _f.read())


def make_handler(game: Game) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/":
                self._html(HTML)
            elif self.path == "/api/state":
                self._json(game.state_for(ALL))
            elif self.path == "/api/reset":
                game.reset()  # same players as before
                self._json(game.state_for(ALL))
            elif self.path == "/api/undo":
                game.undo()
                self._json(game.state_for(ALL))
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            params = parse_qs(self.rfile.read(length).decode())
            if self.path == "/api/move":
                try:
                    move_from = int(params["from"][0])
                    move_to = int(params["to"][0])
                except (KeyError, ValueError):
                    self.send_error(400, "expected from/to")
                    return
                self._json(game.state_for(ALL, status=game.player_move(move_from, move_to, ALL)))
            elif self.path == "/api/reset":
                white = params.get("white", ["human"])[0]
                black = params.get("black", ["human"])[0]
                if white not in PLAYERS or black not in PLAYERS:
                    self.send_error(400, "players must be one of " + ", ".join(PLAYERS))
                    return
                game.reset(white, black)
                self._json(game.state_for(ALL))
            elif self.path == "/api/undo":
                game.undo()
                self._json(game.state_for(ALL))
            else:
                self.send_error(404)

        def _html(self, body: str) -> None:
            data = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _json(self, payload: dict) -> None:
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt: str, *args: object) -> None:
            pass  # silence per-request logging

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--white", choices=list(PLAYERS), default="human", help="White player for the first game")
    parser.add_argument("--black", choices=list(PLAYERS), default="human", help="Black player for the first game")
    args = parser.parse_args()

    game = Game(args.white, args.black)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(game))
    print(f"Serving on http://localhost:{args.port} (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
