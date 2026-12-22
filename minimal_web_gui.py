"""A minimal chess web GUI for power-up chess (human vs. human).

Run (from the repo root):
    python3 minimal_web_gui.py
    python3 minimal_web_gui.py --port 8001

UCI engines are not used: power-up rules (king blasts) cannot be expressed
to a stock UCI engine. The --opponent uci option is accepted for compatibility
but falls back to human vs. human.

Then open http://localhost:8001 in a browser. Works on headless machines;
uses only the Python standard library plus python-chess itself.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import chess
import chess.engine
import chess.svg

HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>python-chess web GUI</title>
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
  #transcript { margin: 12px; width: 560px; max-width: 95vw; height: 220px;
        font-family: monospace; font-size: 13px; }
</style>
</head>
<body>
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
  <button onclick="reset()">New game</button>
  <button onclick="undo()">Undo</button>
  <button onclick="copyTranscript()">Copy transcript</button>
</div>
<textarea id="transcript" readonly spellcheck="false"></textarea>
<script>
const PIECES = __PIECES__;
let selected = null;

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/x-www-form-urlencoded"},
    body: new URLSearchParams(body).toString()});
  return res.json();
}

async function click(square) {
  if (selected === null) {
    const state = await api("/api/state");
    if (state.moves[square] && state.squares[squaresToIdx(square)]) selected = square;
    render(Promise.resolve(state), selected, state.moves[selected] || []);
  } else if (square === selected) {
    // Clicking the selected king on its own square again fires the blast;
    // clicking the selected teleporting rook (or the jumping knight)
    // declines the teleport (or the rest of the multi-jump).
    const state = await api("/api/move", {from: selected, to: selected});
    selected = null;
    render(Promise.resolve(state), null, [], state.status);
  } else {
    const state = await api("/api/move", {from: selected, to: square});
    selected = null;
    render(Promise.resolve(state), null, [], state.status);
  }
}

function squaresToIdx(sq) {
  const file = sq % 8, rank = Math.floor(sq / 8);
  return (7 - rank) * 8 + file;
}

async function render(statePromise, hl, targets = [], status) {
  const state = await statePromise;
  const targetsSet = new Set(targets);
  const board = document.getElementById("board");
  board.innerHTML = "";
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
  document.getElementById("status").textContent = status !== undefined ? status : state.status;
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

async function reset() { selected = null; render(await api("/api/reset")); }
async function undo() {
  const state = await api("/api/undo");
  selected = null;
  render(state, null, [], state.status);
}

render(api("/api/state"));
</script>
</body>
</html>"""


# The classic piece graphics are the (open source) Cburnett set that python-chess
# bundles for its SVG rendering.
HTML = HTML.replace("__PIECES__", json.dumps({
    ("w" if color else "b") + chess.piece_symbol(piece_type).upper():
        chess.svg.piece(chess.Piece(piece_type, color))
    for color in chess.COLORS for piece_type in chess.PIECE_TYPES
}))


class Game:
    """Holds the board state; guarded by a lock for concurrent requests."""

    def __init__(self, engine_path: str | None, move_time: float) -> None:
        # Power-up rules (king blasts) cannot be expressed to a UCI engine, so
        # the engine would compute moves for a different board state.
        self.engine = None
        if engine_path:
            print("Note: UCI engine disabled because power-up rules are active; "
                  "playing human vs human.", file=sys.stderr)
        self.move_time = move_time
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> dict:
        with self.lock:
            self.board = chess.Board()
            self.events: list[str] = []
            return self.state_locked()

    def transcript_locked(self, status: str) -> str:
        """A copyable plain-text record of the game, for bug reports."""
        board = self.board
        lines = ["Power-Up Chess transcript",
                 f"python-chess {chess.__version__} (power-up fork)",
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
            status = game_status(self.board, self.engine is not None)
        squares: list[list[str] | None] = []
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
        return {"squares": squares, "moves": moves, "status": status, "blast_available": blast_available,
                "teleport": self.board.rook_teleport, "knight_jump": self.board.knight_jump,
                "transcript": self.transcript_locked(status)}

    def undo(self) -> dict:
        with self.lock:
            self.events.append(f"undo of ply {len(self.board.move_stack)}")
            # Undo the engine's reply and your move together (if applicable).
            if self.engine is not None and len(self.board.move_stack) >= 2 \
                    and not self.board.is_game_over():
                self.board.pop(); self.board.pop()
            elif self.board.move_stack:
                self.board.pop()
            return self.state_locked()

    def player_move(self, from_sq: int, to_sq: int) -> dict:
        with self.lock:
            state = self._player_move_locked(from_sq, to_sq)
            if state["status"] == "Illegal move":
                # Illegal attempts are part of the record: they are often the bug.
                self.events.append(f"after ply {len(self.board.move_stack)}: tried "
                                   f"{chess.square_name(from_sq)} -> {chess.square_name(to_sq)}: illegal")
                state = self.state_locked("Illegal move")
            return state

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
        if self.board.is_game_over():
            return self.state_locked()
        return self.state_locked()

    def quit(self) -> None:
        if self.engine is not None:
            self.engine.quit()


def game_status(board: chess.Board, has_engine: bool) -> str:
    if board.is_game_over():
        outcome = board.outcome()
        return f"Game over: {outcome.result()} ({outcome.termination.name})"
    if board.rook_teleport is not None:
        side = "White" if board.turn == chess.WHITE else "Black"
        return f"{side} may teleport the rook (click it, then a blue target; click it again to decline)"
    if board.knight_jump is not None:
        side = "White" if board.turn == chess.WHITE else "Black"
        return f"{side} may keep jumping: click the knight, then a capture target (click it again to stop)"
    if not has_engine:
        return "White to move" if board.turn == chess.WHITE else "Black to move"
    return "Your move" if board.turn == chess.WHITE else "Engine thinking..."


def find_engine() -> str | None:
    path = shutil.which("stockfish")
    if path:
        return path
    for path in ("/usr/games/stockfish", "/usr/local/bin/stockfish",
                 os.path.expanduser("~/bin/stockfish")):
        if os.access(path, os.X_OK):
            return path
    return None


def make_handler(game: Game) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/":
                self._html(HTML)
            elif self.path == "/api/state":
                self._json(game.state_locked())
            elif self.path == "/api/reset":
                self._json(game.reset())
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            params = parse_qs(self.rfile.read(length).decode())
            try:
                if self.path == "/api/move":
                    move_from = int(params["from"][0])
                    move_to = int(params["to"][0])
                else:
                    move_from = move_to = -1
            except (KeyError, ValueError):
                self.send_error(400, "expected from/to")
                return
            if self.path == "/api/move":
                self._json(game.player_move(move_from, move_to))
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--opponent", choices=["uci", "human"], default="human",
                        help="Kept for compatibility; power-up games are always human vs human")
    parser.add_argument("--engine", help="Ignored (UCI engines are not supported for power-up chess)")
    parser.add_argument("--time", type=float, default=0.5, help="Ignored (UCI engines are not supported for power-up chess)")
    args = parser.parse_args()

    engine_path: str | None = None
    if args.opponent == "uci":
        print("UCI engines cannot play power-up chess (king blasts); "
              "using human vs human instead.", file=sys.stderr)

    game = Game(engine_path, args.time)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(game))
    print(f"Serving on http://localhost:{args.port} (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        game.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
