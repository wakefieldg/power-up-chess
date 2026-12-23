"""Shared helpers for the Phase 1 complexity analysis.

Every analysis script accepts ``--engine powerup|stock``. ``powerup`` is this
repository's ``powerup_chess`` package; ``stock`` is upstream python-chess at
the fork point (commit 0ae24c07, package ``chess``), extracted with
``git archive`` into ``analysis/_stock/`` on first use. The two packages have
different names, so either can be loaded; ``load_engine()`` exposes the chosen
one as ``common.chess``.

Layering (see spec.md, "Repository layout"): analysis may import
``powerup_chess``, ``engine`` and ``bots``; nothing outside ``analysis/``
may import from here.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import subprocess
import sys
from typing import Any, Iterator

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOCK_COMMIT = "0ae24c07"
STOCK_DIR = os.path.join(REPO, "analysis", "_stock")
RESULTS_DIR = os.path.join(REPO, "analysis", "results")

if REPO not in sys.path:
    sys.path.insert(0, REPO)  # powerup_chess, engine, bots

from bots import is_pending  # noqa: E402,F401  (re-exported for the scripts)

chess: Any = None  # set by load_engine()
ENGINE: str = ""


def ensure_stock() -> str:
    if not os.path.exists(os.path.join(STOCK_DIR, "chess", "__init__.py")):
        os.makedirs(STOCK_DIR, exist_ok=True)
        archive = subprocess.run(["git", "-C", REPO, "archive", STOCK_COMMIT, "chess"],
                                 check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", STOCK_DIR], input=archive, check=True)
    return STOCK_DIR


def load_engine(name: str) -> Any:
    """Import the requested rules package and expose it as ``common.chess``."""
    global chess, ENGINE
    if name == "powerup":
        mod = importlib.import_module("powerup_chess")
    else:
        root = ensure_stock()
        if "chess" in sys.modules:
            mod = sys.modules["chess"]
        else:
            sys.path.insert(0, root)
            mod = importlib.import_module("chess")
        # must be the fork-point snapshot, not some installed python-chess
        assert os.path.dirname(os.path.dirname(os.path.abspath(mod.__file__))) == root, mod.__file__
    chess = mod
    ENGINE = name
    return chess


def engine_arg_parser(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--engine", choices=["powerup", "stock"], default="powerup")
    p.add_argument("--out", help="write JSON results here (default: analysis/results/<script>_<engine>.json)")
    p.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    return p


def write_results(script: str, args: argparse.Namespace, data: dict) -> str:
    path = args.out or os.path.join(RESULTS_DIR, f"{script}_{args.engine}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {"engine": args.engine, **data}
    with open(path, "w") as f:
        json.dump(data, f, indent=1, sort_keys=False)
    return path


# --- power-up aware helpers (degrade gracefully on stock) -------------------


KINDS = ["normal", "queen_knight", "back_pawn_capture", "bishop_bounce", "blast",
         "teleport", "decline", "knight_jump"]


def classify(board, move) -> str:
    """Primary kind of ``move`` in ``board`` (before it is pushed).

    ``bishop_bounce`` = a bishop move to a square its straight diagonal rays
    could not reach (only possible because of the edge reflection).
    """
    c = chess
    if not move:
        return "decline"
    if ENGINE == "stock":
        return "normal"
    if board.rook_teleport is not None:
        return "teleport"
    if board.knight_jump is not None:
        return "knight_jump"
    if board.is_king_blast(move):
        return "blast"
    pt = board.piece_type_at(move.from_square)
    if pt == c.QUEEN and c.BB_KNIGHT_ATTACKS[move.from_square] & c.BB_SQUARES[move.to_square]:
        return "queen_knight"
    if pt == c.PAWN and c.square_file(move.from_square) != c.square_file(move.to_square):
        fr, tr = c.square_rank(move.from_square), c.square_rank(move.to_square)
        if (tr < fr) if board.turn == c.WHITE else (tr > fr):
            return "back_pawn_capture"
    if pt == c.BISHOP:
        straight = c.BB_DIAG_ATTACKS[move.from_square][c.BB_DIAG_MASKS[move.from_square] & board.occupied]
        if not straight & c.BB_SQUARES[move.to_square]:
            return "bishop_bounce"
    return "normal"


def triggers(board) -> str | None:
    """After a push: which pending state (if any) the move opened."""
    if getattr(board, "rook_teleport", None) is not None:
        return "opens_teleport"
    if getattr(board, "knight_jump", None) is not None:
        return "opens_knight_jump"
    return None


def iter_turns(board, max_plies: int = 64) -> list[list]:
    """Return every complete turn from ``board`` as a list of move lists.

    A turn ends when the side to move changes or no legal move is left. The
    board is unchanged afterwards (the list is built before returning, so the
    caller may push freely). Stock chess turns are always one ply.
    """
    return list(_iter_turns(board, max_plies))


def _iter_turns(board, max_plies: int) -> Iterator[list]:
    stack: list = []

    def rec(depth: int) -> Iterator[list]:
        moves = list(board.legal_moves)
        if not moves:
            if stack:
                yield list(stack)
            return
        side = board.turn
        for m in moves:
            board.push(m)
            stack.append(m)
            if board.turn != side or depth >= max_plies:
                yield list(stack)
            else:
                yield from rec(depth + 1)
            stack.pop()
            board.pop()

    yield from rec(1)


def position_hash(board) -> int:
    """64-bit-ish hash of the position incl. power-up state (deterministic: ints only)."""
    return hash(tuple(-1 if x is None else int(x) for x in board._transposition_key()))
