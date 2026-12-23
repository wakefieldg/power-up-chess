"""A minimal web GUI for power-up chess.

Run (from the repo root):
    python3 minimal_web_gui.py
    python3 minimal_web_gui.py --port 8001 --black ab2

Each side is played by a human or by one of the baseline bots from
the bots package: ``random``, ``greedy`` (one move deep) or ``ab2``..``ab5``
(depth-2..5 alpha-beta, searched by the C engine in engine/). Pick the players for each game with the White/Black selectors
on the page (or --white/--black for the first game); bot vs bot works too.

Then open http://localhost:8001 in a browser. Works on headless machines;
uses only the Python standard library plus this repo.
"""

from __future__ import annotations

import argparse
import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import powerup_chess as chess
import powerup_chess.svg

import bots

PLAYERS = {"human": "Human", "random": "Random bot", "greedy": "Greedy bot", "ab2": "Depth-2 bot",
           "ab3": "Depth-3 bot", "ab4": "Depth-4 bot",
           "ab5": "Depth-5 bot (slow)"}
BOT_VS_BOT_DELAY = 0.5  # seconds per move, so bot games are watchable
CHAIN_DELAY = 2.0  # seconds before each follow-up ply of a bot's multi-ply turn
                   # (knight multi-jump, rook teleport/decline), so a human sees the chain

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


class Game:
    """Holds the board state and players; guarded by a lock for concurrent requests.

    Bot moves are computed in a background thread on a copy of the board, so
    the page stays responsive; the browser polls /api/state while a bot is to
    move. ``epoch`` changes on New game and Undo, which discards any bot move
    still being computed for the old position.
    """

    def __init__(self, white: str = "human", black: str = "human") -> None:
        self.lock = threading.Lock()
        self.epoch = 0
        self.reset(white, black)

    # --- game control -------------------------------------------------------

    def reset(self, white: str | None = None, black: str | None = None) -> dict:
        with self.lock:
            if white is not None and black is not None:
                self.players = {chess.WHITE: white, chess.BLACK: black}
            self.bots = {color: bots.make_bot(name, random.Random(), tb=True)
                         for color, name in self.players.items() if name != "human"}
            self.board = chess.Board()
            self.events: list[str] = []
            self.epoch += 1
            self.thinking = False
            self.bot_error: str | None = None
            self._maybe_start_bot_locked()
            return self.state_locked()

    def _maybe_start_bot_locked(self) -> None:
        """Start the bot's move computation if a bot is to move."""
        if self.thinking or self.bot_error or self.board.is_game_over():
            return
        bot = self.bots.get(self.board.turn)
        if bot is None:
            return
        self.thinking = True
        delay = BOT_VS_BOT_DELAY if len(self.bots) == 2 else 0.0
        if bots.is_pending(self.board):  # the bot's turn continues after a capture
            delay = max(delay, CHAIN_DELAY)
        threading.Thread(target=self._bot_worker, daemon=True,
                         args=(self.epoch, len(self.board.move_stack), self.board.copy(stack=False), bot, delay)
                         ).start()

    def _bot_worker(self, epoch: int, ply: int, board: chess.Board, bot, delay: float) -> None:
        start = time.monotonic()
        try:
            move, error = bot.choose(board), None
        except Exception as exc:  # report instead of hanging the game
            move, error = None, f"{type(exc).__name__}: {exc}"
        time.sleep(max(0.0, delay - (time.monotonic() - start)))
        with self.lock:
            if epoch != self.epoch or ply != len(self.board.move_stack):
                return  # New game or Undo happened meanwhile
            self.thinking = False
            if error is not None or move not in self.board.legal_moves:
                self.bot_error = error or f"bot chose illegal move {move}"
                self.events.append(f"after ply {ply}: {self.bot_error}")
                return
            self.board.push(move)
            self._maybe_start_bot_locked()

    def undo(self) -> dict:
        with self.lock:
            self.events.append(f"undo of ply {len(self.board.move_stack)}")
            self.epoch += 1  # discard a bot move in progress
            self.thinking = False
            self.bot_error = None
            humans = {color for color, name in self.players.items() if name == "human"}
            if len(humans) == 1:
                # Human vs bot: go back to the start of the human's previous turn.
                removed_human = False
                while self.board.move_stack:
                    self.board.pop()
                    if self.board.turn in humans:  # that ply was the human's
                        removed_human = True
                    if removed_human and self.board.turn in humans and not bots.is_pending(self.board):
                        break
            elif self.board.move_stack:
                self.board.pop()
            self._maybe_start_bot_locked()
            return self.state_locked()

    def player_move(self, from_sq: int, to_sq: int) -> dict:
        with self.lock:
            if not self._human_to_move_locked():
                return self.state_locked("Not your turn" if not self.board.is_game_over() else None)
            state = self._player_move_locked(from_sq, to_sq)
            if state["status"] == "Illegal move":
                # Illegal attempts are part of the record: they are often the bug.
                self.events.append(f"after ply {len(self.board.move_stack)}: tried "
                                   f"{chess.square_name(from_sq)} -> {chess.square_name(to_sq)}: illegal")
                state = self.state_locked("Illegal move")
            return state

    def _human_to_move_locked(self) -> bool:
        return (not self.thinking and self.players[self.board.turn] == "human"
                and not self.board.is_game_over())

    def _player_move_locked(self, from_sq: int, to_sq: int) -> dict:
        # While a rook teleport is pending, the capturing rook may move to an
        # adjacent open square next to its own queen/king; clicking the rook
        # square again declines (passes the turn).
        if self.board.rook_teleport is not None:
            if from_sq == to_sq:
                if from_sq == self.board.rook_teleport:
                    move = chess.Move.null()
                else:
                    return self.state_locked("Illegal move")
            else:
                if from_sq != self.board.rook_teleport:
                    return self.state_locked("Illegal move")
                move = chess.Move(to_sq, to_sq, drop=chess.ROOK)
        # A knight multi-jump is pending: clicking the knight again stops.
        elif self.board.knight_jump is not None and from_sq == to_sq:
            if from_sq != self.board.knight_jump:
                return self.state_locked("Illegal move")
            move = chess.Move.null()
        # Clicking the king's own square again fires the blast.
        elif from_sq == to_sq:
            move = next((m for m in self.board.legal_moves
                         if m.drop == chess.KING and m.from_square == from_sq), None)
            if move is None:
                return self.state_locked("Illegal move")
        else:
            move = chess.Move(from_sq, to_sq)
        # Auto-promote to queen, for simplicity. Only reaching the opponent's
        # backrank promotes (a reverse capture onto the own backrank does not).
        if move.promotion is None and not move.drop and self.board.piece_type_at(from_sq) == chess.PAWN \
                and chess.square_rank(to_sq) == (7 if self.board.turn == chess.WHITE else 0):
            move = chess.Move(from_sq, to_sq, promotion=chess.QUEEN)
        if move not in self.board.legal_moves:
            return self.state_locked("Illegal move")
        self.board.push(move)
        self._maybe_start_bot_locked()
        return self.state_locked()

    # --- state for the page -------------------------------------------------

    def transcript_locked(self, status: str) -> str:
        """A copyable plain-text record of the game, for bug reports."""
        board = self.board
        lines = ["Power-Up Chess transcript",
                 f"python-chess {chess.__version__} (power-up fork)",
                 f"White: {PLAYERS[self.players[chess.WHITE]]}, Black: {PLAYERS[self.players[chess.BLACK]]}",
                 f"Start FEN: {board.root().fen()}", "", "Moves:"]
        replay = board.root()
        for ply, move in enumerate(board.move_stack, 1):
            side = "white" if replay.turn == chess.WHITE else "black"
            san = replay.san(move) if move else "--"
            replay.push(move)
            lines.append(f"  {ply:>3}. {side:<5} {san:<10} {move.uci()}")
        if not board.move_stack:
            lines.append("  (none)")
        lines += ["", f"Current FEN: {board.fen()}", f"Status: {status}",
                  "Legal moves (uci): " + " ".join(sorted(m.uci() for m in board.legal_moves))]
        if self.events:
            lines += ["", "Events:"] + [f"  {event}" for event in self.events]
        return "\n".join(lines)

    def state_locked(self, status: str | None = None) -> dict:
        if status is None:
            status = self.status_locked()
        squares: list[str | None] = []
        for rank in range(7, -1, -1):  # render top-left = A8 first
            for file in range(8):
                sq = chess.square(file, rank)
                piece = self.board.piece_at(sq)
                squares.append(None if piece is None else
                               ("w" if piece.color else "b") + piece.symbol())
        moves: dict[str, list[int]] = {}
        if self.board.rook_teleport is not None:
            # A teleport is pending: the capturing rook may jump to any of its
            # destinations; clicking its own square again declines.
            src = int(self.board.rook_teleport)
            for move in self.board.legal_moves:
                if move.drop == chess.ROOK:
                    moves.setdefault(str(src), []).append(move.to_square)
        else:
            for move in self.board.legal_moves:
                if move:  # Skip the null move (declining a pending multi-jump).
                    moves.setdefault(str(move.from_square), []).append(move.to_square)
        blast_available = {"white": self.board.blast_available(chess.WHITE),
                           "black": self.board.blast_available(chess.BLACK)}
        game_over = self.board.is_game_over()
        human_to_move = self._human_to_move_locked()
        return {"squares": squares, "moves": moves if human_to_move else {}, "status": status,
                "blast_available": blast_available,
                "teleport": self.board.rook_teleport, "knight_jump": self.board.knight_jump,
                "players": {"white": self.players[chess.WHITE], "black": self.players[chess.BLACK]},
                "thinking": self.thinking, "human_to_move": human_to_move, "game_over": game_over,
                "bot_pending": not game_over and not human_to_move and self.bot_error is None,
                "transcript": self.transcript_locked(status)}

    def status_locked(self) -> str:
        board = self.board
        side = "White" if board.turn == chess.WHITE else "Black"
        if board.is_game_over():
            outcome = board.outcome()
            return f"Game over: {outcome.result()} ({outcome.termination.name})"
        if self.bot_error:
            return f"Bot error: {self.bot_error} (Undo or New game)"
        if self.thinking:
            bot = f"{PLAYERS[self.players[board.turn]]} ({side})"
            if board.knight_jump is not None:
                return f"{bot} may keep jumping with the knight..."
            if board.rook_teleport is not None:
                return f"{bot} may teleport the rook..."
            return f"{bot} thinking..."
        if board.rook_teleport is not None:
            return f"{side} may teleport the rook (click it, then a blue target; click it again to decline)"
        if board.knight_jump is not None:
            return f"{side} may keep jumping: click the knight, then a capture target (click it again to stop)"
        return f"{side} to move"


def make_handler(game: Game) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/":
                self._html(HTML)
            elif self.path == "/api/state":
                with game.lock:
                    self._json(game.state_locked())
            elif self.path == "/api/reset":
                self._json(game.reset())  # same players as before
            elif self.path == "/api/undo":
                self._json(game.undo())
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
                self._json(game.player_move(move_from, move_to))
            elif self.path == "/api/reset":
                white = params.get("white", ["human"])[0]
                black = params.get("black", ["human"])[0]
                if white not in PLAYERS or black not in PLAYERS:
                    self.send_error(400, "players must be one of " + ", ".join(PLAYERS))
                    return
                self._json(game.reset(white, black))
            elif self.path == "/api/undo":
                self._json(game.undo())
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
