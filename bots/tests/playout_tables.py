"""Play won endgames out with the table-backed bots.

From random positions that the tables call a win for the side to move, two
depth-2 bots with endgame tables play each other on the Python board (the
reference rules). The winner takes the shortest mate and the loser the
longest defence, so every game must end in checkmate after exactly the
predicted number of plies.

    PYTHONPATH=. python3 bots/tests/playout_tables.py --games 20
"""

from __future__ import annotations

import argparse
import os
import random
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "engine", "tests"))

import powerup_chess as chess  # noqa: E402

import bots  # noqa: E402
from verify_tables import random_position  # noqa: E402

from engine import pup  # noqa: E402

CLASSES = [("Q", ""), ("R", ""), ("P", ""), ("Q", "R"), ("R", "N"), ("R", "B"), ("Q", "P"), ("P", "P"), ("RP", ""), ("BN", "")]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--games", type=int, default=20, help="per class")
    args = p.parse_args()
    print(pup.tb_init(), "tables")
    rng = random.Random(7)
    failures = 0
    for white, black in CLASSES:
        ok = played = 0
        longest = 0
        tries = 0
        while played < args.games and tries < args.games * 200:
            tries += 1
            b = random_position(rng, white, black)
            if b is None:
                continue
            r = pup.tb_probe(b.fen())
            if not r or r[0] != "win":
                continue
            dtm = r[1]
            players = {chess.WHITE: bots.make_bot("ab2", rng, tb=True), chess.BLACK: bots.make_bot("ab2", rng, tb=True)}
            plies = 0
            while not b.is_game_over() and plies < 400:
                b.push(players[b.turn].choose(b))
                plies += 1
            played += 1
            longest = max(longest, plies)
            if b.is_checkmate() and plies == dtm:
                ok += 1
            else:
                failures += 1
                print(f"   FAIL K{white}K{black}: predicted mate in {dtm}, got {plies} plies, {b.outcome()}")
        print(f"K{white}K{black:2s} {ok}/{played} games mated in exactly the predicted plies (longest {longest})")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
