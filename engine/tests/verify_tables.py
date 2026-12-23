"""Check the endgame tables against the Python rules engine.

For random positions of every material class (both colours, both sides to
move, random blast flags) the Python engine (powerup_chess/__init__.py, not the C
move generator) generates the legal moves. The table value of the position
must equal the best value over its children, each child looked up in the
tables and stepped back one ply (a child with the same side to move, i.e. a
pending teleport/jump, is not negated). Terminal positions must agree with
Python's checkmate / stalemate / insufficient-material rules. Every
position's value must also be unchanged under the board symmetries (left-right
mirror; for pawnless positions all 8; and colour mirroring).

    PYTHONPATH=. python3 engine/tests/verify_tables.py --per-class 2000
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

WIN = 10000
LETTERS = "QRBNP"


def classes(max_pieces: int) -> list[tuple[str, str]]:
    out = []
    for a in LETTERS:
        out.append((a, ""))
    if max_pieces >= 4:
        for i, a in enumerate(LETTERS):
            for b in LETTERS[i:]:
                out.append((a + b, ""))
                out.append((a, b))
    return out


def score(fen: str) -> int | None:
    r = pup.tb_probe(fen)
    if r is None:
        return None
    kind, d = r
    return WIN - d if kind == "win" else -WIN + d if kind == "loss" else 0


def step(v: int) -> int:
    return v - 1 if v > 0 else v + 1 if v < 0 else 0


def random_position(rng: random.Random, white: str, black: str) -> chess.Board | None:
    b = chess.Board(None)
    squares = rng.sample(range(64), 2 + len(white) + len(black))
    b.set_piece_at(squares[0], chess.Piece(chess.KING, chess.WHITE))
    b.set_piece_at(squares[1], chess.Piece(chess.KING, chess.BLACK))
    for sq, sym in zip(squares[2:], white.upper() + black.lower()):
        b.set_piece_at(sq, chess.Piece.from_symbol(sym))
    if rng.random() < 0.5:  # test both colour orientations
        b = b.mirror()
    b.turn = rng.random() < 0.5
    b.blast_used = [rng.random() < 0.5, rng.random() < 0.5]
    # validity: no pawn on the opponent's back rank, kings apart, side not to move not in check
    if b.pawns & chess.BB_RANK_8 & b.occupied_co[chess.WHITE] or b.pawns & chess.BB_RANK_1 & b.occupied_co[chess.BLACK]:
        return None
    if chess.square_distance(b.king(chess.WHITE), b.king(chess.BLACK)) <= 1:
        return None
    if b.was_into_check():
        return None
    return b


def transforms(b: chess.Board) -> list[chess.Board]:
    out = [b.transform(chess.flip_horizontal), b.mirror()]
    if not b.pawns:
        out += [b.transform(chess.flip_vertical), b.transform(chess.flip_diagonal),
                b.transform(chess.flip_anti_diagonal), b.transform(lambda x: chess.flip_vertical(chess.flip_horizontal(x)))]
    return out


def check_class(args) -> dict:
    white, black, n, seed = args
    pup.tb_init()
    rng = random.Random(seed)
    res = {"class": "K" + white + "K" + black, "checked": 0, "errors": []}
    tries = 0
    while res["checked"] < n and tries < n * 50:
        tries += 1
        b = random_position(rng, white, black)
        if b is None:
            continue
        fen = b.fen()
        v = score(fen)
        if v is None:
            res["errors"].append(("not covered", fen))
            continue
        res["checked"] += 1
        # terminal rules (python: checkmate, then insufficient material, then stalemate)
        if b.is_checkmate():
            if v != -WIN:
                res["errors"].append(("checkmate", fen, v))
            continue
        if b.is_insufficient_material() or b.is_stalemate():
            if v != 0:
                res["errors"].append(("draw rule", fen, v))
            continue
        best = None
        for m in b.legal_moves:
            c = b.copy(stack=False)
            c.push(m)
            cv = score(c.fen())
            if cv is None:
                res["errors"].append(("child not covered", fen, m.uci()))
                best = None
                break
            if c.turn != b.turn:
                cv = -cv
            cv = step(cv)
            best = cv if best is None else max(best, cv)
        if best is not None and best != v:
            res["errors"].append(("value", fen, v, best))
        for t in transforms(b):
            tv = score(t.fen())
            if tv != v:
                res["errors"].append(("symmetry", fen, t.fen(), v, tv))
                break
    return res


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--per-class", type=int, default=2000)
    p.add_argument("--max-pieces", type=int, default=4)
    p.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    args = p.parse_args()
    n = pup.tb_init()
    print(f"{n} tables loaded from {pup.TABLES_DIR}")
    t0 = time.time()
    jobs = [(w, b, args.per_class, i) for i, (w, b) in enumerate(classes(args.max_pieces))]
    bad = 0
    with Pool(args.workers) as pool:
        for r in pool.imap(check_class, jobs):
            bad += len(r["errors"])
            print(f"  {r['class']:6s} {r['checked']:6d} positions, {len(r['errors'])} errors")
            for e in r["errors"][:3]:
                print("     ", e)
    print(f"{bad} errors, {time.time() - t0:.0f}s")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
