"""Build analysis/REPORT.md from analysis/results/*.json.

Hand-written interpretation lives in analysis/findings.md and is placed at
the top of the report; everything else is generated.
"""

from __future__ import annotations

import json
import math
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")
ENGINES = ("stock", "powerup")


def load(step: str, engine: str):
    path = os.path.join(RESULTS, f"{step}_{engine}.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def fmt(x) -> str:
    if x is None:
        return "–"
    if isinstance(x, float):
        return f"{x:,.2f}"
    if isinstance(x, int):
        return f"{x:,}"
    return str(x)


def ratio(a, b) -> str:
    return f"{b / a:.2f}×" if a and b is not None else "–"


def table(header: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(fmt(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def perft_section() -> str:
    s, p = load("perft", "stock"), load("perft", "powerup")
    if not (s and p):
        return ""
    out = ["## 1. Perft from the start position", "",
           "Leaf counts at each depth. *Plies* count every push: a rook teleport `R@sq`, a decline `0000` and "
           "a knight-jump continuation are plies by the same side. *Turns* group a side's plies until the "
           "opponent is to move. In stock chess the two are identical. A king blast counts as a capture when "
           "it removes at least one piece.", ""]
    rows = []
    for a, b in zip(s["ply"], p["ply"]):
        rows.append([a["depth"], a["nodes"], b["nodes"], ratio(a["nodes"], b["nodes"]),
                     a["breakdown"].get("captures", 0), b["breakdown"].get("captures", 0),
                     a["breakdown"].get("checks", 0), b["breakdown"].get("checks", 0),
                     a["breakdown"].get("checkmates", 0), b["breakdown"].get("checkmates", 0)])
    out.append(table(["ply depth", "stock", "power-up", "ratio", "captures (s)", "captures (p)",
                      "checks (s)", "checks (p)", "mates (s)", "mates (p)"], rows))
    out += ["", "Turn perft:", ""]
    rows = [[a["depth"], a["nodes"], b["nodes"], ratio(a["nodes"], b["nodes"]),
             b["breakdown"].get("multi_ply_turns", 0), b["breakdown"].get("checkmates", 0)]
            for a, b in zip(s["turn"], p["turn"])]
    out.append(table(["turn depth", "stock", "power-up", "ratio", "multi-ply turns (p)", "mates (p)"], rows))
    last = p["ply"][-1]
    bd = last["breakdown"]
    kinds = ["normal", "queen_knight", "bishop_bounce", "back_pawn_capture", "blast", "teleport", "decline",
             "knight_jump", "opens_teleport", "opens_knight_jump"]
    out += ["", f"Power-up leaf moves at ply depth {last['depth']} by kind "
            "(`bishop_bounce` = target unreachable by a straight diagonal; `opens_*` = the move left a "
            "teleport/jump decision pending):", ""]
    out.append(table(["kind", "count", "share"],
                     [[k, bd.get(k, 0), f"{100 * bd.get(k, 0) / last['nodes']:.2f}%"] for k in kinds]))
    # effective branching per ply from perft growth
    out += ["", "Average branching per ply implied by perft (nodes(d)/nodes(d-1)):", ""]
    rows = []
    for i in range(1, len(s["ply"])):
        rows.append([s["ply"][i]["depth"], s["ply"][i]["nodes"] / s["ply"][i - 1]["nodes"],
                     p["ply"][i]["nodes"] / p["ply"][i - 1]["nodes"]])
    out.append(table(["depth", "stock", "power-up"], rows))
    return "\n".join(out)


def openings_section() -> str:
    out = []
    s, p = load("openings_raw", "stock"), load("openings_raw", "powerup")
    if s and p:
        out += ["## 2. Opening breadth", "",
                "### 2.1 Distinct positions after n turns (all legal play)", "",
                "Positions deduplicated by the engine's transposition key, which includes the power-up state. "
                "The stock column reproduces the known sequence 20, 400, 5,362, 72,078, 822,518 "
                "(OEIS A083276).", ""]
        rows = [[a["turns"], a["distinct"], b["distinct"], ratio(a["distinct"], b["distinct"]),
                 a["distinct_mates"], b["distinct_mates"], b["multi_ply_turns"]]
                for a, b in zip(s["levels"], p["levels"])]
        out.append(table(["turns", "stock", "power-up", "ratio", "mated positions (s)", "mated positions (p)",
                          "multi-ply turns (p)"], rows))
        for name, d in (("stock", s), ("power-up", p)):
            first = next((l["turns"] for l in d["levels"] if l["distinct_mates"]), None)
            out.append(("\n" if name == "stock" else "") + f"- Shortest possible game ({name}): "
                       + (f"checkmate after {first} turns." if first else "no mate within the searched depth."))
    s, p = load("openings_plausible", "stock"), load("openings_plausible", "powerup")
    if s and p:
        out += ["", "### 2.2 Plausible openings", "",
                f"Each ply keeps only the moves the depth-{p.get('search_depth')} bot scores within "
                f"{p.get('margin')} cp of its best move. The bot uses the same material + centralisation eval "
                "for both games. Distinct positions after n turns:", ""]
        rows = [[a["turns"], a["distinct"], b["distinct"], ratio(a["distinct"], b["distinct"]),
                 a["distinct_mates"], b["distinct_mates"]]
                for a, b in zip(s["levels"], p["levels"])]
        out.append(table(["turns", "stock", "power-up", "ratio", "mates (s)", "mates (p)"], rows))
        rows = []
        for a, b in zip(s["levels"], p["levels"]):
            rows.append([a["turns"], a["leaves"] / max(1, prev_a) if (prev_a := _prev(s, a)) else a["leaves"],
                         b["leaves"] / max(1, prev_b) if (prev_b := _prev(p, b)) else b["leaves"]])
        out += ["", "Plausible turns per position (expansions / parents):", "",
                table(["turns", "stock", "power-up"], rows)]
    return "\n".join(out)


def _prev(d, level):
    i = d["levels"].index(level)
    return d["levels"][i - 1]["distinct"] if i else None


def log10_tree(games: list[dict], key: str = "turn_bf") -> float | None:
    """Mean over games of sum(log10 branching) along the game: log10 of the game-tree size
    implied by typical lines."""
    vals = [sum(math.log10(x) for _, x in g[key] if x > 0) for g in games if g[key]]
    return statistics.mean(vals) if vals else None


def stats_section() -> str:
    out = ["## 3. Self-play statistics", "",
           "Each bot plays itself. Searching bots open with 2 random plies so their games differ. "
           "Ply cap 500 (reported as `PLY_CAP`, result `*`). Draws by fivefold repetition and the 75-move "
           "rule are automatic; claimable draws are not claimed. Branching is measured at the start of every "
           "turn. *Turn branching* expands teleport/decline/jump choices into complete turns. *Plausible* = moves "
           "within 30 cp of best by a depth-2 search, sampled every 6 turns: the effective branching factor.", ""]
    any_ = False
    for bot in ("random", "greedy", "ab2"):
        s, p = load(f"stats_{bot}", "stock"), load(f"stats_{bot}", "powerup")
        if not (s and p):
            continue
        any_ = True
        a, b = s["summary"], p["summary"]
        rows = [
            ["games", a["games"], b["games"]],
            ["plies (mean / median)", f"{a['plies_mean']} / {a['plies_median']}", f"{b['plies_mean']} / {b['plies_median']}"],
            ["turns (mean / median)", f"{a['turns_mean']} / {a['turns_median']}", f"{b['turns_mean']} / {b['turns_median']}"],
            ["results", _dict(a["results"]), _dict(b["results"])],
            ["terminations", _dict(a["terminations"]), _dict(b["terminations"])],
            ["legal moves per turn (mean)", a["ply_bf_mean"], b["ply_bf_mean"]],
            ["complete turns per turn (mean)", a["turn_bf_mean"], b["turn_bf_mean"]],
            ["plausible moves (mean)", a["plausible_mean"], b["plausible_mean"]],
            ["plausible / legal", a["plausible_fraction_mean"], b["plausible_fraction_mean"]],
            ["log10 game-tree size along played lines", _r(log10_tree(s["games"])), _r(log10_tree(p["games"]))],
            ["games where a blast was used", "–", f"{b['games_with_blast']} (mean turn {b['blast_turn_mean']})"],
            ["plies/s per worker (incl. bot)", a["plies_per_second_per_worker"], b["plies_per_second_per_worker"]],
        ]
        out += [f"### 3.{['random', 'greedy', 'ab2'].index(bot) + 1} `{bot}` vs `{bot}`", "",
                table(["", "stock", "power-up"], rows), "",
                "Power-up move kinds per game: " + ", ".join(f"{k} {v}" for k, v in b["move_kinds_per_game"].items()),
                ""]
        # phase table
        keys = sorted(set(a["turn_bf_by_turn"]) | set(b["turn_bf_by_turn"]), key=lambda k: int(k.split("-")[0]))[:10]
        rows = [[k, (a["turn_bf_by_turn"].get(k) or [None])[0], (b["turn_bf_by_turn"].get(k) or [None])[0],
                 (a["plausible_by_turn"].get(k) or [None])[0], (b["plausible_by_turn"].get(k) or [None])[0]]
                for k in keys]
        out += ["Branching by game phase (turn number buckets):", "",
                table(["turns", "branching (s)", "branching (p)", "plausible (s)", "plausible (p)"], rows), ""]
    return "\n".join(out) if any_ else ""


def _dict(d: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(d.items(), key=lambda kv: -kv[1]))


def _r(x):
    return round(x, 1) if x is not None else None


def estimates_section() -> str:
    out = ["## 4. Complexity estimates", ""]
    rows = []
    for bot in ("random", "greedy", "ab2"):
        s, p = load(f"stats_{bot}", "stock"), load(f"stats_{bot}", "powerup")
        if s and p:
            rows.append([f"game tree along `{bot}` lines (log10)", _r(log10_tree(s["games"])), _r(log10_tree(p["games"]))])
    s, p = load("stats_ab2", "stock"), load("stats_ab2", "powerup")
    if s and p:
        for name, d in (("stock", s), ("power-up", p)):
            pl = [x[1] for g in d["games"] for x in g["plausible"] if x[1] > 0]
            d["_eff"] = math.log10(statistics.geometric_mean(pl)) * d["summary"]["turns_median"] if pl else None
        rows.append(["*effective* tree: geomean(plausible)^median turns, ab2 (log10)", _r(s["_eff"]), _r(p["_eff"])])
    if rows:
        out.append(table(["estimate", "stock", "power-up"], rows))
    out += ["", "State space: power-up positions are stock positions plus extra state, so the stock estimate "
            "(~4.8×10^44 legal positions, Tromp 2021) is a floor. The extras are 2 blast flags (×4), pending "
            "teleport/jump squares (only right after a rook or knight capture), and pawns that may stand on their "
            "own back rank (56 instead of 48 squares per pawn). Together these add at most a couple of orders of "
            "magnitude. They do not change the class of the game."]
    return "\n".join(out)


def main() -> None:
    parts = ["# Power-Up Chess: game complexity vs stock chess (Phase 1)", "",
             "Generated by `analysis/report.py` from `analysis/results/*.json` "
             "(re-run with `python3 analysis/run_all.py`). Stock chess = upstream python-chess at the fork point "
             "(0ae24c07), run through the same scripts.", ""]
    findings = os.path.join(HERE, "findings.md")
    if os.path.exists(findings):
        with open(findings) as f:
            parts += [f.read().strip(), ""]
    for sec in (perft_section(), openings_section(), stats_section(), estimates_section()):
        if sec:
            parts += [sec, ""]
    path = os.path.join(HERE, "REPORT.md")
    with open(path, "w") as f:
        f.write("\n".join(parts))
    print(path)


if __name__ == "__main__":
    main()
