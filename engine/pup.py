"""ctypes wrapper for the power-up chess C engine (engine/libpup.so).

Positions are passed as FEN strings (with the bu=/rt=/kj= extensions) and
moves as UCI strings, exactly as powerup_chess writes them, so no C structs
cross the boundary. The library is built with ``make`` on first use if it is
missing or older than its sources.

    from engine import pup
    pup.legal_moves(board.fen())            # ['K@e1', 'g1h3', ...]
    pup.root_scores(board.fen(), depth=2)   # [('e2e4', 31), ...]
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
LIB_PATH = os.path.join(HERE, "libpup.so")
TABLES_DIR = os.path.join(HERE, "tables")
_SOURCES = [os.path.join(HERE, "src", f) for f in ("pup.c", "pup.h", "tb.c")]
_tb_loaded = None
_tb_lock = threading.Lock()
_lock = threading.Lock()
_lib = None


def _needs_build() -> bool:
    if not os.path.exists(LIB_PATH):
        return True
    built = os.path.getmtime(LIB_PATH)
    return any(os.path.getmtime(s) > built for s in _SOURCES if os.path.exists(s))


def load() -> ctypes.CDLL:
    """Load (building first if needed) and return the C library."""
    global _lib
    with _lock:
        if _lib is None:
            if _needs_build():
                subprocess.run(["make", "-s", "libpup.so"], cwd=HERE, check=True)
            lib = ctypes.CDLL(LIB_PATH)
            lib.pup_legal_moves.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.pup_legal_moves.restype = ctypes.c_int
            lib.pup_apply.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
            lib.pup_apply.restype = ctypes.c_int
            lib.pup_fen.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.pup_fen.restype = ctypes.c_int
            lib.pup_perft.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
            lib.pup_perft.restype = ctypes.c_longlong
            lib.pup_root_scores.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                            ctypes.c_char_p, ctypes.POINTER(ctypes.c_longlong)]
            lib.pup_tb_init.argtypes = [ctypes.c_char_p]
            lib.pup_tb_init.restype = ctypes.c_int
            lib.pup_tb_probe.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]
            lib.pup_tb_probe.restype = ctypes.c_int
            lib.pup_root_scores.restype = ctypes.c_int
            _lib = lib
    return _lib


def available() -> bool:
    try:
        load()
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def legal_moves(fen: str) -> list[str]:
    buf = ctypes.create_string_buffer(4096)
    n = load().pup_legal_moves(fen.encode(), buf)
    if n < 0:
        raise ValueError(f"bad FEN: {fen}")
    return buf.value.decode().split() if n else []


def apply(fen: str, uci: str) -> str:
    """FEN after the move (raises ValueError if the move is illegal)."""
    buf = ctypes.create_string_buffer(256)
    if load().pup_apply(fen.encode(), uci.encode(), buf):
        raise ValueError(f"illegal move {uci} in {fen}")
    return buf.value.decode()


def fen(fen: str) -> str:
    """Round-trip a FEN through the C board (normalised like python-chess)."""
    buf = ctypes.create_string_buffer(256)
    if load().pup_fen(fen.encode(), buf):
        raise ValueError(f"bad FEN: {fen}")
    return buf.value.decode()


def perft(fen: str, depth: int, turns: bool = False) -> int:
    n = load().pup_perft(fen.encode(), depth, int(turns))
    if n < 0:
        raise ValueError(f"bad FEN: {fen}")
    return n


def root_scores(fen: str, depth: int = 2, qdepth: int = 4, margin: int = 0,
                use_tb: bool = False) -> tuple[list[tuple[str, int]], int]:
    """Port of ``bots.Searcher.root_scores``: (uci, score) for every
    root move (moves more than ``margin`` below the best may be fail-low
    bounds), plus the node count. With ``use_tb`` (and tables loaded by
    tb_init), positions with <= 4 pieces get exact mate scores from the
    endgame tables."""
    if use_tb:
        tb_init()
    buf = ctypes.create_string_buffer(16384)
    nodes = ctypes.c_longlong(0)
    n = load().pup_root_scores(fen.encode(), depth, qdepth, margin, int(use_tb), buf, ctypes.byref(nodes))
    if n < 0:
        raise ValueError(f"bad FEN: {fen}")
    parts = buf.value.decode().split()
    return [(parts[i], int(parts[i + 1])) for i in range(0, len(parts), 2)], nodes.value


def tb_init(directory: str | None = None) -> int:
    """Load the endgame tables (default engine/tables, built with
    ``engine/pupc tbgen engine/tables``). Returns the number of tables found;
    later calls without a directory reuse the first result."""
    global _tb_loaded
    lib = load()
    with _tb_lock:
        if directory is None and _tb_loaded is not None:
            return _tb_loaded
        _tb_loaded = lib.pup_tb_init((directory or TABLES_DIR).encode())
        return _tb_loaded


def tb_probe(fen: str) -> tuple[str, int] | None:
    """('win'|'draw'|'loss', plies to mate) for the side to move, or None if
    the position is not covered (more than 4 pieces, castling rights, or the
    table is missing)."""
    tb_init()
    score = ctypes.c_int(0)
    r = load().pup_tb_probe(fen.encode(), ctypes.byref(score))
    if r < 0:
        raise ValueError(f"bad FEN: {fen}")
    if r == 0:
        return None
    v = score.value
    if v > 0:
        return "win", 10000 - v
    if v < 0:
        return "loss", v + 10000
    return "draw", 0
