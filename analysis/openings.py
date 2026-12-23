"""Opening breadth: distinct positions reachable after n turns.

--mode raw        every legal turn; positions deduplicated with the engine's
                  transposition key (includes blast/teleport/jump state).
                  Also counts distinct checkmated positions per depth, which
                  gives the shortest possible game (stock: fool's mate, 4 plies).
--mode plausible  only moves the depth-2 bot scores within --margin
                  centipawns of its best move (applied to every ply decision,
                  including teleport/decline/jump choices). This measures how
                  many openings are *reasonable*, not just legal.

    PYTHONPATH=. python3 analysis/openings.py --engine powerup --mode raw --depth 5
"""

from __future__ import annotations

import os
import sys
import time
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

_CFG: dict = {}


def _init(engine: str, cfg: dict) -> None:
    if common.chess is None:
        common.load_engine(engine)
    _CFG.update(cfg)


def _expand_raw(fens: list[str]):
    """Children of each parent; returns (dict hash->fen or set of hashes, mates, leaves, multi)."""
    keep_fen = _CFG["keep_fen"]
    children: dict | set = {} if keep_fen else set()
    mates: set = set()
    leaves = multi = 0
    for fen in fens:
        board = common.chess.Board(fen)
        for turn in common.iter_turns(board):
            for m in turn:
                board.push(m)
            leaves += 1
            multi += len(turn) > 1
            h = common.position_hash(board)
            if keep_fen:
                if h not in children:
                    children[h] = board.fen()
            else:
                children.add(h)
            if board.is_check() and not any(True for _ in board.legal_moves):
                mates.add(h)
            for _ in turn:
                board.pop()
    return children, mates, leaves, multi


def _plausible_turns(board, searcher, margin):
    """Plausible complete turns, expanding pending sub-ply choices plausibly."""
    out = []
    moves, _ = searcher.plausible(board, margin)
    side = board.turn
    for m in moves:
        board.push(m)
        if board.turn != side or not any(True for _ in board.legal_moves):
            out.append([m])
        else:
            out.extend([m] + t for t in _plausible_turns(board, searcher, margin))
        board.pop()
    return out


def _expand_plausible(fens: list[str]):
    import bots
    searcher = bots.Searcher(_CFG["search_depth"])
    children: dict = {}
    mates: set = set()
    leaves = multi = 0
    for fen in fens:
        board = common.chess.Board(fen)
        if not any(True for _ in board.legal_moves):
            continue
        for turn in _plausible_turns(board, searcher, _CFG["margin"]):
            for m in turn:
                board.push(m)
            leaves += 1
            multi += len(turn) > 1
            h = common.position_hash(board)
            children.setdefault(h, board.fen())
            if board.is_check() and not any(True for _ in board.legal_moves):
                mates.add(h)
            for _ in turn:
                board.pop()
    return children, mates, leaves, multi


def bfs(engine: str, mode: str, depth: int, workers: int, cfg: dict) -> list[dict]:
    start = common.chess.Board()
    level = {common.position_hash(start): start.fen()}
    rows = []
    for n in range(1, depth + 1):
        t0 = time.time()
        last = n == depth
        parents = list(level.values())
        chunk = max(1, min(2000, len(parents) // (workers * 8) or 1))
        if mode == "plausible":
            chunk = 1
        chunks = [parents[i:i + chunk] for i in range(0, len(parents), chunk)]
        fn = _expand_raw if mode == "raw" else _expand_plausible
        merged: dict | set = set() if (last and mode == "raw") else {}
        mates: set = set()
        leaves = multi = 0
        with Pool(workers, initializer=_init, initargs=(engine, {**cfg, "keep_fen": not last})) as pool:
            for ch, mt, lv, mu in pool.imap_unordered(fn, chunks):
                if isinstance(merged, set):
                    merged |= ch if isinstance(ch, set) else set(ch)
                else:
                    for h, f in ch.items():
                        merged.setdefault(h, f)
                mates |= mt
                leaves += lv
                multi += mu
        row = {"turns": n, "leaves": leaves, "distinct": len(merged), "distinct_mates": len(mates),
               "multi_ply_turns": multi, "seconds": round(time.time() - t0, 1)}
        rows.append(row)
        print(row, flush=True)
        level = merged if isinstance(merged, dict) else {}
    return rows


def main() -> None:
    p = common.engine_arg_parser(__doc__)
    p.add_argument("--mode", choices=["raw", "plausible"], default="raw")
    p.add_argument("--depth", type=int, default=5, help="turns")
    p.add_argument("--margin", type=int, default=30, help="plausible: centipawns below best")
    p.add_argument("--search-depth", type=int, default=2, help="plausible: bot search depth in turns")
    args = p.parse_args()
    common.load_engine(args.engine)
    cfg = {"margin": args.margin, "search_depth": args.search_depth}
    rows = bfs(args.engine, args.mode, args.depth, args.workers, cfg)
    print(common.write_results(f"openings_{args.mode}", args,
                               {"mode": args.mode, **({} if args.mode == "raw" else cfg), "levels": rows}))


if __name__ == "__main__":
    main()
