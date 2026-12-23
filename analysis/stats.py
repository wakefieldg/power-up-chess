"""Self-play game statistics: branching, game length, endings, power-up usage.

Plays games between identical bots (random, greedy, abN). Searching bots
open with --random-plies uniformly random plies so their games differ.

Per game it records, at every turn start: the number of legal moves (ply
branching) and the number of distinct complete turns (turn branching, which
expands teleport/decline/jump choices). For searching bots it also samples
every --sample-every turns the number of *plausible* moves (depth-2 score
within --margin cp of best): the effective branching factor.

    PYTHONPATH=. python3 analysis/stats.py --engine powerup --bot ab2 --games 64
"""

from __future__ import annotations

import os
import random
import statistics
import sys
import time
from collections import Counter
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

_CFG: dict = {}


def _init(cfg: dict) -> None:
    _CFG.update(cfg)


def play(seed: int) -> dict:
    import bots
    cfg = _CFG
    rng = random.Random(seed)
    bot = bots.make_bot(cfg["bot"], rng)
    sampler = bots.Searcher(2) if cfg["bot"] != "random" and cfg["sample_every"] else None
    board = common.chess.Board()
    plies = turns = 0
    ply_bf: list[tuple[int, int]] = []    # (turn index, legal moves) at turn start
    turn_bf: list[tuple[int, int]] = []   # (turn index, distinct complete turns)
    plaus: list[tuple[int, int, int]] = []  # (turn index, plausible, legal)
    kinds: Counter = Counter()
    blast_turn = {}
    t0 = time.time()
    termination = None
    while True:
        outcome = board.outcome(claim_draw=False)
        if outcome:
            termination = outcome.termination.name
            result = outcome.result()
            break
        if plies >= cfg["ply_cap"]:
            termination, result = "PLY_CAP", "*"
            break
        if not common.is_pending(board):
            legal = board.legal_moves.count()
            ply_bf.append((turns, legal))
            if cfg["turn_bf"]:
                turn_bf.append((turns, len(common.iter_turns(board))))
            if sampler and turns % cfg["sample_every"] == 0 and plies >= cfg["random_plies"]:
                moves, _ = sampler.plausible(board, cfg["margin"])
                plaus.append((turns, len(moves), legal))
        if plies < cfg["random_plies"] and cfg["bot"] != "random":
            move = rng.choice(list(board.legal_moves))
        else:
            move = bot.choose(board)
        k = common.classify(board, move)
        kinds[k] += 1
        if k == "blast":
            blast_turn["white" if board.turn else "black"] = turns
        side = board.turn
        board.push(move)
        t = common.triggers(board)
        if t:
            kinds[t] += 1
        plies += 1
        if board.turn != side:
            turns += 1
    return {"seed": seed, "plies": plies, "turns": turns, "result": result, "termination": termination,
            "ply_bf": ply_bf, "turn_bf": turn_bf, "plausible": plaus, "kinds": dict(kinds),
            "blast_turn": blast_turn, "seconds": round(time.time() - t0, 2)}


def summarize(games: list[dict], bucket: int = 20) -> dict:
    def mean(xs):
        return round(statistics.mean(xs), 2) if xs else None

    def by_phase(key):
        buckets: dict[int, list[int]] = {}
        for g in games:
            for item in g[key]:
                buckets.setdefault(item[0] // bucket * bucket, []).append(item[1])
        return {f"{b}-{b + bucket - 1}": [mean(v), len(v)] for b, v in sorted(buckets.items())}

    plaus = [p for g in games for p in g["plausible"]]
    total_plies = sum(g["plies"] for g in games)
    kinds = Counter()
    for g in games:
        kinds.update(g["kinds"])
    return {
        "games": len(games),
        "plies_mean": mean([g["plies"] for g in games]),
        "plies_median": statistics.median([g["plies"] for g in games]),
        "turns_mean": mean([g["turns"] for g in games]),
        "turns_median": statistics.median([g["turns"] for g in games]),
        "results": dict(Counter(g["result"] for g in games)),
        "terminations": dict(Counter(g["termination"] for g in games)),
        "ply_bf_mean": mean([x for g in games for _, x in g["ply_bf"]]),
        "turn_bf_mean": mean([x for g in games for _, x in g["turn_bf"]]),
        "ply_bf_by_turn": by_phase("ply_bf"),
        "turn_bf_by_turn": by_phase("turn_bf"),
        "plausible_mean": mean([p[1] for p in plaus]),
        "plausible_fraction_mean": mean([p[1] / p[2] for p in plaus]),
        "plausible_samples": len(plaus),
        "plausible_by_turn": by_phase("plausible"),
        "move_kinds_per_game": {k: round(v / len(games), 3) for k, v in sorted(kinds.items())},
        "games_with_blast": sum(1 for g in games if g["blast_turn"]),
        "blast_turn_mean": mean([t for g in games for t in g["blast_turn"].values()]),
        "plies_per_second_per_worker": round(total_plies / sum(g["seconds"] for g in games), 1),
    }


def main() -> None:
    p = common.engine_arg_parser(__doc__)
    p.add_argument("--bot", default="random", help="random | greedy | ab2 | ab3 ...")
    p.add_argument("--games", type=int, default=200)
    p.add_argument("--ply-cap", type=int, default=500)
    p.add_argument("--random-plies", type=int, default=2)
    p.add_argument("--sample-every", type=int, default=6, help="plausible-move sample interval in turns (0: off)")
    p.add_argument("--margin", type=int, default=30)
    p.add_argument("--no-turn-bf", action="store_true")
    p.add_argument("--seed", type=int, default=1)
    args = p.parse_args()
    common.load_engine(args.engine)
    cfg = {"bot": args.bot, "ply_cap": args.ply_cap, "random_plies": args.random_plies,
           "sample_every": args.sample_every, "margin": args.margin, "turn_bf": not args.no_turn_bf}
    t0 = time.time()
    games = []
    with Pool(args.workers, initializer=_init, initargs=(cfg,)) as pool:
        for i, g in enumerate(pool.imap_unordered(play, range(args.seed * 100000, args.seed * 100000 + args.games))):
            games.append(g)
            if (i + 1) % max(1, args.games // 10) == 0:
                print(f"{i + 1}/{args.games} games, {time.time() - t0:.0f}s", flush=True)
    summary = summarize(games)
    print({k: v for k, v in summary.items() if not k.endswith("_by_turn")})
    path = common.write_results(f"stats_{args.bot}", args,
                                {"config": cfg, "wall_seconds": round(time.time() - t0, 1),
                                 "summary": summary, "games": games})
    print(path)


if __name__ == "__main__":
    main()
