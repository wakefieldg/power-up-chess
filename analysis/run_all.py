"""Run the full Phase 1 analysis for both engines, then write REPORT.md.

    python3 analysis/run_all.py            # everything (~1-2 h on 8 cores)
    python3 analysis/run_all.py --quick    # small sizes, for testing
    python3 analysis/run_all.py --only stats_ab2

Each step is a separate process (the two engines are both named ``chess``).
Results go to analysis/results/<step>_<engine>.json; existing results are
skipped unless --force.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")

FULL = {
    "perft": ["perft.py", "--depth", "6", "--turn-depth", "5"],
    "openings_raw": ["openings.py", "--mode", "raw", "--depth", "5"],
    "openings_plausible": ["openings.py", "--mode", "plausible", "--depth", "4", "--margin", "30"],
    "stats_random": ["stats.py", "--bot", "random", "--games", "400"],
    "stats_greedy": ["stats.py", "--bot", "greedy", "--games", "200"],
    "stats_ab2": ["stats.py", "--bot", "ab2", "--games", "64", "--sample-every", "6"],
}
QUICK = {
    "perft": ["perft.py", "--depth", "4", "--turn-depth", "3"],
    "openings_raw": ["openings.py", "--mode", "raw", "--depth", "3"],
    "openings_plausible": ["openings.py", "--mode", "plausible", "--depth", "2"],
    "stats_random": ["stats.py", "--bot", "random", "--games", "16"],
    "stats_greedy": ["stats.py", "--bot", "greedy", "--games", "8"],
    "stats_ab2": ["stats.py", "--bot", "ab2", "--games", "8", "--ply-cap", "80"],
}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--quick", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--only", nargs="*")
    p.add_argument("--engines", nargs="*", default=["stock", "powerup"])
    args = p.parse_args()
    steps = QUICK if args.quick else FULL
    env = {**os.environ, "PYTHONPATH": ""}  # each script picks its own engine
    for name, cmd in steps.items():
        if args.only and name not in args.only:
            continue
        for engine in args.engines:
            out = os.path.join(RESULTS, f"{name}_{engine}.json")
            if os.path.exists(out) and not args.force:
                print(f"skip {name} {engine} (exists)", flush=True)
                continue
            t0 = time.time()
            print(f"== {name} {engine}", flush=True)
            subprocess.run([sys.executable, os.path.join(HERE, cmd[0]), *cmd[1:],
                            "--engine", engine, "--out", out], check=True, env=env)
            print(f"== {name} {engine} done in {time.time() - t0:.0f}s", flush=True)
    subprocess.run([sys.executable, os.path.join(HERE, "report.py")], check=True)


if __name__ == "__main__":
    main()
