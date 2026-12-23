"""Check the C engine against the Python reference (powerup_chess/__init__.py).

Positions come from random games (captures preferred half the time, so
teleport/knight-jump pending states, blasts, back-rank pawns, promotions,
en passant and castling all occur). For every position:

  * the sorted legal move lists (UCI) must be equal;
  * the FEN must round-trip identically;
  * for every --apply-every'th position, the FEN after each legal move must
    equal python-chess's push() result.

The C search is checked against the Python reference search by
bots/tests/verify_search.py (the search belongs to the bots layer).

    PYTHONPATH=. python3 engine/tests/verify_movegen.py --games 400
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

import powerup_chess as chess  # noqa: E402

from engine import pup  # noqa: E402

ARGS: argparse.Namespace


def positions(seed: int, max_plies: int = 300):
    rng = random.Random(seed)
    board = chess.Board()
    for _ in range(max_plies):
        moves = list(board.legal_moves)
        if not moves or board.is_game_over():
            break
        yield board.fen()
        caps = [m for m in moves if board.is_capture(m)]
        board.push(rng.choice(caps) if caps and rng.random() < 0.5 else rng.choice(moves))


def check_game(seed: int) -> dict:
    stats = {"positions": 0, "moves": 0, "applied": 0, "pending": 0, "errors": []}
    for i, fen in enumerate(positions(seed)):
        stats["positions"] += 1
        ref = chess.Board(fen)
        if ref.rook_teleport is not None or ref.knight_jump is not None:
            stats["pending"] += 1
        py_moves = sorted(m.uci() for m in ref.legal_moves)
        c_moves = sorted(pup.legal_moves(fen))
        stats["moves"] += len(py_moves)
        if py_moves != c_moves:
            stats["errors"].append(("legal", fen, sorted(set(py_moves) - set(c_moves)), sorted(set(c_moves) - set(py_moves))))
            continue
        if ref.fen() != pup.fen(fen):
            stats["errors"].append(("fen", fen, ref.fen(), pup.fen(fen)))
        if i % ARGS.apply_every == 0:
            for m in ref.legal_moves:
                b = chess.Board(fen)
                b.push(m)
                c = pup.apply(fen, m.uci())
                stats["applied"] += 1
                if b.fen() != c:
                    stats["errors"].append(("apply", fen, m.uci(), b.fen(), c))
    return stats


def main() -> None:
    global ARGS
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--games", type=int, default=400)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--apply-every", type=int, default=5)
    p.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ARGS = p.parse_args()
    pup.load()
    t0 = time.time()
    total = {"positions": 0, "moves": 0, "applied": 0, "pending": 0}
    errors = []
    with Pool(ARGS.workers) as pool:
        for s in pool.imap_unordered(check_game, range(ARGS.seed * 10000, ARGS.seed * 10000 + ARGS.games)):
            for k in total:
                total[k] += s[k]
            errors += s["errors"]
    print(f"movegen: {total['positions']} positions ({total['pending']} pending), {total['moves']} legal moves, "
          f"{total['applied']} moves applied, {len(errors)} mismatches, {time.time() - t0:.0f}s")
    for e in errors[:10]:
        print("  MISMATCH", e)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
