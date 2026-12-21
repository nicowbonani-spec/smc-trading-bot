"""Exploratory exit variants of spec v4.1 on 2019-2023.

    python scripts/run_tjr_explore.py

Entries are those of v4.1. The four variants and their values were written down
before the run. 2019-2023 has been used for many rule sets, so a good result
here is a hint and no proof. Data from 2024 on is never loaded.
Writes reports/tjr_explore_exits.md, .json and one trade list per variant.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.run_tjr import RUNS, STEPS, load  # noqa: E402
from smcbot.backtest.report import breakdown, max_share_of_profit, stats  # noqa: E402
from smcbot.backtest.tjr_test import (Market, all_signals, backtest, max_drawdown_pct, random_run,  # noqa: E402
                                      trading_days)
from smcbot.strategy.tjr import SYMBOLS, IndexData, TjrConfig  # noqa: E402

VARIANTS = {                      # name: (exits, traded indexes)
    "v4.1": ("levels", SYMBOLS),  # reference, must repeat the known result
    "A": ("early_1r", SYMBOLS),
    "B": ("near_level", SYMBOLS),
    "A-Nasdaq": ("early_1r", ("NSXUSD",)),
    "B-Nasdaq": ("near_level", ("NSXUSD",)),
}
LEVELS = {"x1": 1.0, "x1.5": 1.5, "x0": 0.0}
G: dict = {}


def random_pf(job: tuple[str, int]) -> float:
    name, seed = job
    return stats(random_run(G["trades"][name], G["data"], G["markets"]["x1"], G["days"], seed))["profit_factor"]


def main() -> None:
    start, end, min_trades = STEPS["step1"]
    m1 = load(start, end)
    days = trading_days(start, end)
    data = {s: IndexData(s, m1[s], TjrConfig()) for s in SYMBOLS}
    signals, _ = all_signals(data, days)
    markets = {k: {s: Market(s, m1[s], mult) for s in SYMBOLS} for k, mult in LEVELS.items()}
    runs = {}
    for name, (exits, traded) in VARIANTS.items():
        mine = [[x for x in day if x.symbol in traded] for day in signals]
        runs[name] = {k: backtest(mine, markets[k], TjrConfig(exits=exits)) for k in LEVELS}
    G.update(trades={n: r["x1"] for n, r in runs.items()}, data=data, markets=markets, days=days)
    jobs = [(n, seed) for n in VARIANTS if n != "v4.1" for seed in range(RUNS)]
    with mp.get_context("fork").Pool() as pool:
        pfs = pool.map(random_pf, jobs, chunksize=5)

    head = "| Variante | Trades | Treffer | Profitfaktor | bei 1,5x Kosten | ohne Kosten | Schnitt | Rückgang | besser als Zufall | bestanden |"
    lines = ["# TJR v4.1: Varianten beim Ausstieg, 2019 bis 2023 (Erkundung, kein Beweis)", "", head,
             "| --- " * 10 + "|"]
    detail, summary = [], {}
    for name, r in runs.items():
        t = r["x1"]
        s, pf15, pf0 = stats(t["r"]), stats(r["x1.5"]["r"])["profit_factor"], stats(r["x0"]["r"])["profit_factor"]
        rnd = np.array([p for (n, _), p in zip(jobs, pfs) if n == name])
        beaten = int((s["profit_factor"] > rnd).sum()) if len(rnd) else None
        dd = max_drawdown_pct(t["r"])
        passed = beaten is not None and all([s["profit_factor"] >= 1.3, pf15 > 1.1, s["trades"] >= min_trades, dd < 10,
                                             max_share_of_profit(t, "year") <= 0.5, beaten >= 95])
        summary[name] = dict(stats=s, pf_x15=pf15, pf_x0=pf0, dd=dd, beaten=beaten, passed=passed,
                             random_median=float(np.median(rnd)) if len(rnd) else None)
        lines.append(f"| {name} | {s['trades']} | {s['win_rate']:.0%} | {s['profit_factor']:.2f} | {pf15:.2f} | {pf0:.2f} | "
                     f"{s['avg_r']:+.3f}R | {dd:.1f} % | {'-' if beaten is None else f'{beaten} von {RUNS}'} | "
                     f"{'-' if beaten is None else 'ja' if passed else 'nein'} |")
        detail += [f"## {name}", "", "```", breakdown(t, "year").round(3).to_string(), "",
                   breakdown(t, "exit_reason").round(3).to_string(), "```", ""]
        if name != "v4.1":
            t.to_csv(f"reports/tjr_explore_{name}.csv", index=False)
    Path("reports/tjr_explore_exits.md").write_text("\n".join(lines + [""] + detail), encoding="utf-8")
    Path("reports/tjr_explore_exits.json").write_text(json.dumps(summary, indent=1))
    print("\n".join(lines + [""] + detail))


if __name__ == "__main__":
    main()
