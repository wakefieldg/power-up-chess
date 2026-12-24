"""One power-up chess game: board, players, seats and the bot worker thread.

Used by the multi-game server (``server.app``) and by the single-game local
GUI (``minimal_web_gui.py``).

Seats: each human colour has a seat owned by a named user (the logged-in
user on the server), given with :meth:`Game.claim_seat`. Methods that act
on the game take ``colors``, the set of colours the caller owns (from
:meth:`Game.seats_for`); the local GUI passes both colours. Everyone else is
a spectator.

Bot moves are computed in a background thread on a copy of the board, so
requests stay responsive. ``epoch`` changes on New game, Undo and close,
which discards any bot move still being computed for the old position.
"""

from __future__ import annotations

import random
import threading
import time

import powerup_chess as chess

import bots

PLAYERS = {"human": "Human", "random": "Random bot", "greedy": "Greedy bot", "ab2": "Depth-2 bot",
           "ab3": "Depth-3 bot", "ab4": "Depth-4 bot",
           "ab5": "Depth-5 bot (slow)"}
COLOR_NAMES = {chess.WHITE: "white", chess.BLACK: "black"}
COLORS_BY_NAME = {name: color for color, name in COLOR_NAMES.items()}
BOT_VS_BOT_DELAY = 0.5  # seconds per move, so bot games are watchable
CHAIN_DELAY = 2.0  # seconds before each follow-up ply of a bot's multi-ply turn
                   # (knight multi-jump, rook teleport/decline), so a human sees the chain

# The C engine lazily initialises process-wide tables (attack tables, endgame
# table classes) without locking, so searches from different games must not
# overlap. Searches up to depth 4 take well under a second, so one at a time
# is fine.
SEARCH_LOCK = threading.Lock()


class Game:
    """Holds the board state, players and seats; guarded by ``lock``.

    Methods ending in ``_locked`` expect the caller to hold the lock.
    """

    def __init__(self, white: str = "human", black: str = "human", *, game_id: str = "",
                 bot_vs_bot_delay: float = BOT_VS_BOT_DELAY, chain_delay: float = CHAIN_DELAY) -> None:
        self.id = game_id
        self.created = time.time()
        self.bot_vs_bot_delay = bot_vs_bot_delay
        self.chain_delay = chain_delay
        self.lock = threading.Lock()
        self.epoch = 0
        self.version = 0
        self.closed = False
        self.reset(white, black)

    # --- seats --------------------------------------------------------------

    def claim_seat(self, color: chess.Color, owner: str) -> bool:
        """Give the open human seat for ``color`` to ``owner``; False if that
        colour is a bot or already taken. One owner may hold both seats."""
        with self.lock:
            if not owner or self.players[color] != "human" or self.seats[color] is not None:
                return False
            self.seats[color] = owner
            self._changed_locked()
            return True

    def seats_for(self, owner: str | None) -> set[chess.Color]:
        """The colours whose seat ``owner`` holds (empty for spectators)."""
        if not owner:
            return set()
        with self.lock:
            return {color for color, seat in self.seats.items() if seat == owner}

    def open_seats_locked(self) -> list[chess.Color]:
        return [color for color in chess.COLORS if self.players[color] == "human" and self.seats[color] is None]

    # --- game control -------------------------------------------------------

    def reset(self, white: str | None = None, black: str | None = None) -> None:
        """New game (used by the local GUI); keeps the players unless given."""
        with self.lock:
            if white is not None and black is not None:
                self.players = {chess.WHITE: white, chess.BLACK: black}
            self.bots = {color: bots.make_bot(name, random.Random(), tb=True)
                         for color, name in self.players.items() if name != "human"}
            self.seats: dict[chess.Color, str | None] = {chess.WHITE: None, chess.BLACK: None}
            self.board = chess.Board()
            self.events: list[str] = []
            self.epoch += 1
            self.thinking = False
            self.bot_error: str | None = None
            self.resigned: chess.Color | None = None
            self.takeback_request: chess.Color | None = None
            self.finished_at: float | None = None
            self._changed_locked()
            self._maybe_start_bot_locked()

    def close(self) -> None:
        """Stop the game: discard any bot move in progress and start no more."""
        with self.lock:
            self.closed = True
            self.epoch += 1

    def _changed_locked(self) -> None:
        self.version += 1
        self.last_activity = time.time()
        if not self.over_locked():
            self.finished_at = None  # e.g. a finished game against a bot was undone
        elif self.finished_at is None:
            self.finished_at = self.last_activity

    def over_locked(self) -> bool:
        return self.resigned is not None or self.board.is_game_over()

    def _maybe_start_bot_locked(self) -> None:
        """Start the bot's move computation if a bot is to move."""
        if self.closed or self.thinking or self.bot_error or self.over_locked():
            return
        bot = self.bots.get(self.board.turn)
        if bot is None:
            return
        self.thinking = True
        delay = self.bot_vs_bot_delay if len(self.bots) == 2 else 0.0
        if bots.is_pending(self.board):  # the bot's turn continues after a capture
            delay = max(delay, self.chain_delay)
        threading.Thread(target=self._bot_worker, daemon=True,
                         args=(self.epoch, len(self.board.move_stack), self.board.copy(stack=False), bot, delay)
                         ).start()

    def _bot_worker(self, epoch: int, ply: int, board: chess.Board, bot, delay: float) -> None:
        start = time.monotonic()
        try:
            with SEARCH_LOCK:
                move, error = bot.choose(board), None
        except Exception as exc:  # report instead of hanging the game
            move, error = None, f"{type(exc).__name__}: {exc}"
        time.sleep(max(0.0, delay - (time.monotonic() - start)))
        with self.lock:
            if epoch != self.epoch or ply != len(self.board.move_stack):
                return  # New game, Undo or close happened meanwhile
            self.thinking = False
            if error is not None or move not in self.board.legal_moves:
                self.bot_error = error or f"bot chose illegal move {move}"
                self.events.append(f"after ply {ply}: {self.bot_error}")
            else:
                self.board.push(move)
                self.takeback_request = None
            self._changed_locked()
            self._maybe_start_bot_locked()

    def _undo_to_turn_of_locked(self, color: chess.Color) -> None:
        """Go back to the start of ``color``'s previous turn."""
        removed = False
        while self.board.move_stack:
            self.board.pop()
            if self.board.turn == color:  # that ply was color's
                removed = True
            if removed and self.board.turn == color and not bots.is_pending(self.board):
                break

    def _apply_undo_locked(self, humans: set[chess.Color], requester: chess.Color | None) -> None:
        self.events.append(f"undo of ply {len(self.board.move_stack)}")
        self.epoch += 1  # discard a bot move in progress
        self.thinking = False
        self.bot_error = None
        self.takeback_request = None
        if len(humans) == 1:
            # Human vs bot: back to the start of the human's previous turn.
            self._undo_to_turn_of_locked(next(iter(humans)))
        elif requester is not None:
            self._undo_to_turn_of_locked(requester)
        elif self.board.move_stack:
            self.board.pop()
        self._changed_locked()
        self._maybe_start_bot_locked()

    def undo(self, colors: set[chess.Color] | None = None) -> str | None:
        """Undo, as allowed for a caller holding ``colors``; returns an error
        message, or None on success.

        ``colors=None`` is the local GUI: undo is always allowed (one ply, or
        back to the human's turn against a bot). Otherwise: against a bot, the
        human may undo freely; between two humans, one requests a takeback and
        the opponent accepts it by asking for undo too; bot games cannot be
        undone by spectators.
        """
        with self.lock:
            humans = {color for color, name in self.players.items() if name == "human"}
            if colors is None:
                self._apply_undo_locked(humans, None)
                return None
            mine = colors & humans
            if not mine:
                return "Only a player can undo"
            if self.resigned is not None:
                return "The game is over"
            if not self.board.move_stack:
                return "Nothing to undo"
            if len(humans) == 1 or mine == humans:
                self._apply_undo_locked(humans, None)
                return None
            (me,) = mine
            if self.takeback_request is not None and self.takeback_request != me:
                self._apply_undo_locked(humans, self.takeback_request)  # accepted
                return None
            if not self._has_moved_locked(me):
                return "You have no move to take back"
            self.takeback_request = me
            self.events.append(f"after ply {len(self.board.move_stack)}: {COLOR_NAMES[me]} asked for a takeback")
            self._changed_locked()
            return None

    def _has_moved_locked(self, color: chess.Color) -> bool:
        replay = self.board.root()
        for move in self.board.move_stack:
            if replay.turn == color:
                return True
            replay.push(move)
        return False

    def _can_undo_locked(self, mine: set[chess.Color], humans: set[chess.Color]) -> bool:
        if not mine or not self.board.move_stack:
            return False
        if len(humans) == 1 or mine == humans:
            return True
        (me,) = mine  # between two people: accept theirs, or ask once I have moved
        return (self.takeback_request is not None and self.takeback_request != me) or self._has_moved_locked(me)

    def resign(self, colors: set[chess.Color]) -> str | None:
        with self.lock:
            mine = [color for color in colors if self.players[color] == "human"]
            if not mine:
                return "Only a player can resign"
            if self.over_locked():
                return "The game is over"
            # A device holding both seats resigns for the side to move.
            self.resigned = self.board.turn if self.board.turn in mine else mine[0]
            self.epoch += 1
            self.thinking = False
            self.takeback_request = None
            self.events.append(f"after ply {len(self.board.move_stack)}: {COLOR_NAMES[self.resigned]} resigned")
            self._changed_locked()
            return None

    def player_move(self, from_sq: int, to_sq: int, colors: set[chess.Color]) -> str | None:
        """Play a click move for a caller holding ``colors``; returns an error
        message (``"Illegal move"``, ``"Not your turn"``) or None."""
        with self.lock:
            if not self._my_turn_locked(colors):
                return "The game is over" if self.over_locked() else "Not your turn"
            error = self._player_move_locked(from_sq, to_sq)
            if error == "Illegal move":
                # Illegal attempts are part of the record: they are often the bug.
                self.events.append(f"after ply {len(self.board.move_stack)}: tried "
                                   f"{chess.square_name(from_sq)} -> {chess.square_name(to_sq)}: illegal")
            return error

    def _my_turn_locked(self, colors: set[chess.Color]) -> bool:
        return (not self.thinking and self.board.turn in colors and self.players[self.board.turn] == "human"
                and not self.over_locked())

    def _player_move_locked(self, from_sq: int, to_sq: int) -> str | None:
        if not (0 <= from_sq < 64 and 0 <= to_sq < 64):
            return "Illegal move"
        # While a rook teleport is pending, the capturing rook may move to an
        # adjacent open square next to its own queen/king; clicking the rook
        # square again declines (passes the turn).
        if self.board.rook_teleport is not None:
            if from_sq != self.board.rook_teleport:
                return "Illegal move"
            move = chess.Move.null() if from_sq == to_sq else chess.Move(to_sq, to_sq, drop=chess.ROOK)
        # A knight multi-jump is pending: clicking the knight again stops.
        elif self.board.knight_jump is not None and from_sq == to_sq:
            if from_sq != self.board.knight_jump:
                return "Illegal move"
            move = chess.Move.null()
        # Clicking the king's own square again fires the blast.
        elif from_sq == to_sq:
            move = next((m for m in self.board.legal_moves
                         if m.drop == chess.KING and m.from_square == from_sq), None)
            if move is None:
                return "Illegal move"
        else:
            move = chess.Move(from_sq, to_sq)
        # Auto-promote to queen, for simplicity. Only reaching the opponent's
        # backrank promotes (a reverse capture onto the own backrank does not).
        if move.promotion is None and not move.drop and self.board.piece_type_at(from_sq) == chess.PAWN \
                and chess.square_rank(to_sq) == (7 if self.board.turn == chess.WHITE else 0):
            move = chess.Move(from_sq, to_sq, promotion=chess.QUEEN)
        if move not in self.board.legal_moves:
            return "Illegal move"
        self.board.push(move)
        self.takeback_request = None
        self._changed_locked()
        self._maybe_start_bot_locked()
        return None

    # --- state for the page -------------------------------------------------

    def label_locked(self, color: chess.Color) -> str:
        kind = self.players[color]
        if kind != "human":
            return PLAYERS[kind]
        return self.seats[color] or "Human"

    def transcript_locked(self, status: str) -> str:
        """A copyable plain-text record of the game, for bug reports."""
        board = self.board
        lines = ["Power-Up Chess transcript",
                 f"python-chess {chess.__version__} (power-up fork)",
                 f"White: {self.label_locked(chess.WHITE)}, Black: {self.label_locked(chess.BLACK)}",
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

    def summary_locked(self) -> dict:
        """The game as listed in the lobby."""
        return {"id": self.id,
                "players": {COLOR_NAMES[c]: self.players[c] for c in chess.COLORS},
                "labels": {COLOR_NAMES[c]: self.label_locked(c) for c in chess.COLORS},
                "seats": {COLOR_NAMES[c]: self.seats[c] for c in chess.COLORS},
                "open_seats": [COLOR_NAMES[c] for c in self.open_seats_locked()],
                "thinking": self.thinking, "bot_error": self.bot_error is not None,
                "ply": len(self.board.move_stack), "move_number": self.board.fullmove_number,
                "turn": COLOR_NAMES[self.board.turn], "game_over": self.over_locked(),
                "status": self.status_locked(), "created": self.created, "last_activity": self.last_activity}

    def state_for(self, colors: set[chess.Color], since: int | None = None, status: str | None = None) -> dict:
        """The game as seen by a caller holding ``colors``. If ``since`` is
        the current version, only ``{"version", "unchanged"}`` is returned."""
        with self.lock:
            if since is not None and since == self.version and status is None:
                return {"version": self.version, "unchanged": True}
            return self.state_locked(colors, status)

    def state_locked(self, colors: set[chess.Color], status: str | None = None) -> dict:
        if status is None:
            status = self.status_locked()
        squares: list[str | None] = []
        for rank in range(7, -1, -1):  # render top-left = A8 first
            for file in range(8):
                piece = self.board.piece_at(chess.square(file, rank))
                squares.append(None if piece is None else ("w" if piece.color else "b") + piece.symbol())
        my_turn = self._my_turn_locked(colors)
        moves: dict[str, list[int]] = {}
        if my_turn:
            if self.board.rook_teleport is not None:
                # A teleport is pending: the capturing rook may jump to any of
                # its destinations; clicking its own square again declines.
                src = int(self.board.rook_teleport)
                for move in self.board.legal_moves:
                    if move.drop == chess.ROOK:
                        moves.setdefault(str(src), []).append(move.to_square)
            else:
                for move in self.board.legal_moves:
                    if move:  # Skip the null move (declining a pending multi-jump).
                        moves.setdefault(str(move.from_square), []).append(move.to_square)
        last = self.board.move_stack[-1] if self.board.move_stack else None
        last_move = None if not last else [last.from_square, last.to_square]
        game_over = self.over_locked()
        humans = {color for color, name in self.players.items() if name == "human"}
        mine = colors & humans
        return {"id": self.id, "version": self.version,
                "squares": squares, "moves": moves, "status": status,
                "blast_available": {"white": self.board.blast_available(chess.WHITE),
                                    "black": self.board.blast_available(chess.BLACK)},
                "teleport": self.board.rook_teleport, "knight_jump": self.board.knight_jump,
                "last_move": last_move,
                "players": {COLOR_NAMES[c]: self.players[c] for c in chess.COLORS},
                "labels": {COLOR_NAMES[c]: self.label_locked(c) for c in chess.COLORS},
                "open_seats": [COLOR_NAMES[c] for c in self.open_seats_locked()],
                "my_colors": [COLOR_NAMES[c] for c in chess.COLORS if c in mine],
                "turn": COLOR_NAMES[self.board.turn],
                "takeback_request": COLOR_NAMES.get(self.takeback_request),
                "can_undo": self._can_undo_locked(mine, humans) and not game_over,
                "can_resign": bool(mine) and not game_over,
                "thinking": self.thinking, "my_turn": my_turn, "human_to_move": my_turn, "game_over": game_over,
                "bot_pending": not game_over and self.thinking and self.bot_error is None,
                "transcript": self.transcript_locked(status)}

    def status_locked(self) -> str:
        board = self.board
        side = "White" if board.turn == chess.WHITE else "Black"
        if self.resigned is not None:
            loser = "White" if self.resigned == chess.WHITE else "Black"
            return f"Game over: {'0-1' if self.resigned == chess.WHITE else '1-0'} ({loser} resigned)"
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
        if self.takeback_request is not None:
            asker = "White" if self.takeback_request == chess.WHITE else "Black"
            return f"{asker} asks for a takeback ({side} to move; the opponent can accept with Undo)"
        if board.rook_teleport is not None:
            return f"{side} may teleport the rook (click it, then a blue target; click it again to decline)"
        if board.knight_jump is not None:
            return f"{side} may keep jumping: click the knight, then a capture target (click it again to stop)"
        return f"{side} to move"
