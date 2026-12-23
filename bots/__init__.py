"""Bot players for power-up chess (also used by the complexity analysis).

Rules-agnostic: works on a ``powerup_chess.Board`` and on a stock
python-chess ``chess.Board`` (the analysis compares the two). The rules
module is taken from the board's class, so this package never chooses or
imports a rules package for the caller. The search is a negamax alpha-beta
whose depth counts *turns*: while a rook teleport or knight jump is pending
the same side moves again, so the score is **not** negated and the depth is
not decremented for that sub-ply.

The evaluation is intentionally simple and identical for both games
(material + small centralisation terms), so comparisons measure the rules,
not tuning. Power-up pieces are stronger than their stock values (a queen
that also jumps like a knight, bouncing bishops), which this eval ignores.

For power-up boards the search runs in the C engine (engine/libpup.so via
engine/pup.py), a validated port of exactly this algorithm that is ~1000x
faster. It falls back to the Python search for stock boards, when the library
cannot be built, when ``Searcher(pure_python=True)``, or when
PUP_PURE_PYTHON=1 is set.

Layering (see spec.md, "Repository layout"): this package may import
``powerup_chess`` and ``engine``; it must not import ``analysis`` or any GUI.
"""

from __future__ import annotations

import os
import random
import sys
from types import ModuleType

import powerup_chess

MATE = 100_000
_PUP = None  # engine.pup module, or False if unavailable


def rules(board) -> ModuleType:
    """The rules module (``powerup_chess`` or stock ``chess``) that defines ``board``."""
    return sys.modules[type(board).__module__]


def is_pending(board) -> bool:
    """A teleport or knight-jump decision is pending (same side moves again)."""
    return getattr(board, "rook_teleport", None) is not None or getattr(board, "knight_jump", None) is not None


def c_engine(board=None):
    """The C engine wrapper if it can search ``board`` (a power-up board), else None."""
    global _PUP
    if os.environ.get("PUP_PURE_PYTHON") == "1":
        return None
    if board is not None and not isinstance(board, powerup_chess.Board):
        return None
    if _PUP is None:
        try:
            from engine import pup
            _PUP = pup if pup.available() else False
        except Exception:
            _PUP = False
    return _PUP or None


VALUES = {1: 100, 2: 300, 3: 325, 4: 500, 5: 900, 6: 0}  # PAWN..KING
# centre bonus by Chebyshev distance from the centre (0..3)
_CENTRE = [0] * 64
for _sq in range(64):
    _f, _r = _sq % 8, _sq // 8
    _d = max(abs(2 * _f - 7), abs(2 * _r - 7)) // 2  # 0 (centre) .. 3 (edge)
    _CENTRE[_sq] = 3 - _d


def evaluate(board) -> int:
    """Score from the side to move's point of view, in centipawns."""
    c = rules(board)
    s = 0
    for color, sign in ((c.WHITE, 1), (c.BLACK, -1)):
        occ = board.occupied_co[color]
        for pt, bb in ((c.PAWN, board.pawns), (c.KNIGHT, board.knights), (c.BISHOP, board.bishops),
                       (c.ROOK, board.rooks), (c.QUEEN, board.queens)):
            pcs = bb & occ
            s += sign * VALUES[pt] * c.popcount(pcs)
            if pt in (c.KNIGHT, c.BISHOP, c.PAWN):
                w = 6 if pt == c.KNIGHT else 3
                for sq in c.scan_forward(pcs):
                    s += sign * w * _CENTRE[sq]
    return s if board.turn == c.WHITE else -s


def _victim_value(board, m) -> int:
    if not m:
        return 0
    pt = board.piece_type_at(m.to_square)
    return VALUES.get(pt, 0) if pt else 0


def _ordered(board, moves):
    return sorted(moves, key=lambda m: -(_victim_value(board, m) * 10 + (1 if board.is_capture(m) else 0)))


class Searcher:
    def __init__(self, depth: int, qdepth: int = 4, use_tb: bool = False, pure_python: bool = False):
        self.use_tb = use_tb  # endgame tables (C engine only; engine/tables)
        self.pure_python = pure_python  # never use the C engine (reference search)
        self.depth = depth
        self.qdepth = qdepth
        self.nodes = 0

    def search(self, board, depth: int, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        moves = list(board.legal_moves)
        if not moves:
            return -MATE + ply if board.is_check() else 0
        pending = is_pending(board)
        if depth <= 0 and not pending:
            return self.qsearch(board, moves, alpha, beta, ply, self.qdepth)
        side = board.turn
        best = -MATE * 2
        for m in _ordered(board, moves):
            board.push(m)
            if board.turn == side:
                v = self.search(board, depth, alpha, beta, ply + 1)
            else:
                v = -self.search(board, depth - 1, -beta, -alpha, ply + 1)
            board.pop()
            if v > best:
                best = v
            if v > alpha:
                alpha = v
            if alpha >= beta:
                break
        return best

    def qsearch(self, board, moves, alpha: int, beta: int, ply: int, qd: int) -> int:
        stand = evaluate(board)
        if stand >= beta or qd <= 0:
            return stand
        alpha = max(alpha, stand)
        best = stand
        side = board.turn
        for m in _ordered(board, [m for m in moves if board.is_capture(m)]):
            board.push(m)
            child = list(board.legal_moves)
            if not child:
                v = (-MATE + ply + 1 if board.is_check() else 0)
                v = v if board.turn == side else -v
            elif board.turn == side:  # pending sub-ply: try its options, same perspective
                v = self._pending_q(board, child, alpha, beta, ply + 1, qd - 1)
            else:
                v = -self.qsearch(board, child, -beta, -alpha, ply + 1, qd - 1)
            board.pop()
            if v > best:
                best = v
            if v > alpha:
                alpha = v
            if alpha >= beta:
                break
        return best

    def _pending_q(self, board, moves, alpha, beta, ply, qd):
        side = board.turn
        best = -MATE * 2
        for m in moves:
            board.push(m)
            child = list(board.legal_moves)
            if not child:
                v = (-MATE + ply + 1 if board.is_check() else 0)
                v = v if board.turn == side else -v
            elif board.turn == side:
                v = self._pending_q(board, child, alpha, beta, ply + 1, qd - 1)
            else:
                v = -self.qsearch(board, child, -beta, -alpha, ply + 1, max(qd - 1, 0))
            board.pop()
            best = max(best, v)
            alpha = max(alpha, v)
            if alpha >= beta:
                break
        return best

    def root_scores(self, board, margin: int = 0) -> list[tuple[int, object]]:
        """Scores of root moves; moves more than ``margin`` below best may be
        reported as fail-low bounds (they are not "plausible" anyway)."""
        pup = None if self.pure_python else c_engine(board)
        if pup is not None:
            scored, nodes = pup.root_scores(board.fen(), self.depth, self.qdepth, margin, use_tb=self.use_tb)
            self.nodes += nodes
            return [(v, rules(board).Move.from_uci(u)) for u, v in scored]
        side = board.turn
        best = -MATE * 2
        out = []
        for m in _ordered(board, list(board.legal_moves)):
            board.push(m)
            lo = best - margin - 1
            if board.turn == side:
                v = self.search(board, self.depth, lo, MATE * 2, 1)
            else:
                v = -self.search(board, self.depth - 1, -MATE * 2, -lo, 1)
            board.pop()
            out.append((v, m))
            best = max(best, v)
        return out

    def plausible(self, board, margin: int):
        scored = self.root_scores(board, margin)
        best = max(v for v, _ in scored)
        return [m for v, m in scored if v >= best - margin], best


class RandomBot:
    name = "random"

    def __init__(self, rng: random.Random):
        self.rng = rng

    def choose(self, board):
        return self.rng.choice(list(board.legal_moves))


class SearchBot:
    """depth=1 without quiescence is the 'greedy' bot."""

    def __init__(self, depth: int, rng: random.Random, qdepth: int = 4, tb: bool = False):
        self.s = Searcher(depth, qdepth, use_tb=tb)
        self.rng = rng
        self.name = f"ab{depth}" + ("" if qdepth else "-noq")

    def choose(self, board):
        best_moves, _ = self.s.plausible(board, 0)
        return self.rng.choice(best_moves)


def make_bot(name: str, rng: random.Random, tb: bool = False):
    """``tb``: searching bots use the 3/4-piece endgame tables (if built), so
    they play endgames with <= 4 pieces perfectly and steer towards won ones."""
    if name == "random":
        return RandomBot(rng)
    if name == "greedy":
        b = SearchBot(1, rng, qdepth=0, tb=tb)
        b.name = "greedy"
        return b
    if name.startswith("ab"):
        return SearchBot(int(name[2:]), rng, tb=tb)
    raise ValueError(name)
