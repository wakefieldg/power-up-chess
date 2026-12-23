"""Perft from the start position, counted in plies and in turns.

ply perft  : every push counts (teleport ``R@sq``, decline ``0000`` and
             knight-jump continuations are plies of the same side).
turn perft : a node is a complete turn (all plies until the side to move
             changes); this is the branching a player actually faces.

For the ply perft the leaf moves are broken down by kind (see
``common.classify``) and by the pending state they open. Also counts
captures, checks and checkmates at the leaves, like the classic perft tables.

    PYTHONPATH=. python3 analysis/perft.py --engine powerup --depth 5
"""

from __future__ import annotations

import sys
import os
import time
from collections import Counter
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402


def ply_perft(board, depth: int, tally: Counter) -> int:
    moves = list(board.legal_moves)
    if depth == 1:
        for m in moves:
            tally[common.classify(board, m)] += 1
            if board.is_capture(m):
                tally["captures"] += 1
            board.push(m)
            t = common.triggers(board)
            if t:
                tally[t] += 1
            if board.is_check():
                tally["checks"] += 1
                if not any(True for _ in board.legal_moves):
                    tally["checkmates"] += 1
            board.pop()
        return len(moves)
    n = 0
    for m in moves:
        board.push(m)
        n += ply_perft(board, depth - 1, tally)
        board.pop()
    return n


def turn_perft(board, depth: int, tally: Counter) -> int:
    n = 0
    for turn in common.iter_turns(board):
        for m in turn:
            board.push(m)
        if depth == 1:
            n += 1
            if len(turn) > 1:
                tally["multi_ply_turns"] += 1
            if board.is_check() and not any(True for _ in board.legal_moves):
                tally["checkmates"] += 1
        else:
            n += turn_perft(board, depth - 1, tally)
        for _ in turn:
            board.pop()
    return n


def _job(args):
    kind, uci_path, depth = args
    board = common.chess.Board()
    for u in uci_path:
        board.push_uci(u)
    tally: Counter = Counter()
    if depth == 0:
        return 1, tally
    f = ply_perft if kind == "ply" else turn_perft
    return f(board, depth, tally), tally


def run(kind: str, depth: int, workers: int) -> dict:
    """Split at the root (ply: root moves; turn: root turns) across workers."""
    board = common.chess.Board()
    if kind == "ply":
        roots = [[m.uci()] for m in board.legal_moves]
    else:
        roots = [[m.uci() for m in t] for t in common.iter_turns(board)]
    t0 = time.time()
    total, tally = 0, Counter()
    if depth == 1:
        total, tally = _job((kind, [], 1))
    else:
        with Pool(workers) as pool:
            for n, t in pool.imap_unordered(_job, [(kind, r, depth - 1) for r in roots]):
                total += n
                tally.update(t)
    return {"depth": depth, "nodes": total, "seconds": round(time.time() - t0, 2),
            "breakdown": dict(sorted(tally.items()))}


def main() -> None:
    p = common.engine_arg_parser(__doc__)
    p.add_argument("--depth", type=int, default=5, help="max ply depth")
    p.add_argument("--turn-depth", type=int, default=None, help="max turn depth (default: same as --depth)")
    args = p.parse_args()
    common.load_engine(args.engine)
    out = {"ply": [], "turn": []}
    for d in range(1, args.depth + 1):
        r = run("ply", d, args.workers)
        out["ply"].append(r)
        print("ply ", r, flush=True)
    for d in range(1, (args.turn_depth or args.depth) + 1):
        r = run("turn", d, args.workers)
        out["turn"].append(r)
        print("turn", r, flush=True)
    print(common.write_results("perft", args, out))


if __name__ == "__main__":
    main()
