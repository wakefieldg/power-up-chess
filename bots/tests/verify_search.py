"""Check the C search against the Python reference search (bots.Searcher).

Positions come from the same random games as engine/tests/verify_movegen.py.
On each, the depth-2 Python search (``Searcher(2, pure_python=True)``) and the
C search (``engine.pup.root_scores``) must give the same set of best moves
(within --margin).

    PYTHONPATH=. python3 bots/tests/verify_search.py --search 200
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import time
from multiprocessing import Pool

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "engine", "tests"))

import powerup_chess as chess  # noqa: E402

import bots  # noqa: E402
from engine import pup  # noqa: E402
from verify_movegen import positions  # noqa: E402

ARGS: argparse.Namespace


def check_search(fen: str):
    board = chess.Board(fen)
    py, _ = bots.Searcher(2, pure_python=True).plausible(board, ARGS.margin)
    scored, _ = pup.root_scores(fen, 2, 4, ARGS.margin)
    best = max(s for _, s in scored)
    c = {u for u, s in scored if s >= best - ARGS.margin}
    return fen, sorted(m.uci() for m in py) == sorted(c), sorted(m.uci() for m in py), sorted(c)


def main() -> None:
    global ARGS
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--search", type=int, default=200, help="positions for the search comparison")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--margin", type=int, default=30)
    p.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ARGS = p.parse_args()
    pup.load()
    rng = random.Random(ARGS.seed)
    fens = []
    while len(fens) < ARGS.search:
        fs = list(positions(rng.randrange(10 ** 9), max_plies=rng.randrange(4, 120)))
        if fs:
            fens.append(fs[-1])
    t0 = time.time()
    with Pool(ARGS.workers) as pool:
        res = pool.map(check_search, fens)
    bad = [r for r in res if not r[1]]
    print(f"search: {len(res)} positions, {len(bad)} with different best-move sets, {time.time() - t0:.0f}s")
    for r in bad[:10]:
        print("  MISMATCH", r)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
