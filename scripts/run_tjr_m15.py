"""Exploration of 22 Dec 2026: the v4.1 setup on M15 (direction) and M5 (entry), 2019-2023.

    python scripts/run_tjr_m15.py

Everything counted in candles stays as in v4.1, only the candles are larger, so
stops grow and costs weigh less. Three groups are tested: both indexes, EURUSD
with GBPUSD, and gold. Groups, sessions and pass criteria were written down
before the run. 2019-2023 has been used for many rule sets: a good result is a
hint and no proof. Data from 2024 on is never loaded.
Writes reports/tjr_m15.md, .json and one trade list per group.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import sys
from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.run_tjr import RUNS, STEPS  # noqa: E402
from smcbot.backtest.report import breakdown, max_share_of_profit, stats  # noqa: E402
from smcbot.backtest.tjr_test import (Market, all_signals, backtest, max_drawdown_pct, random_run,  # noqa: E402
                                      trading_days)
from smcbot.data.store import load_m1  # noqa: E402
from smcbot.sessions import Window  # noqa: E402
from smcbot.strategy.tjr import SYMBOLS, IndexData, Session, TjrConfig  # noqa: E402
from smcbot.timeutil import LONDON, NEW_YORK  # noqa: E402

CFG = TjrConfig(bias_min=15, entry_min=5)


def session(name: str, tz, watch: time, start: time, end: time) -> Session:
    return Session(name, Window(f"{name}_watch", tz, watch, end), Window(f"{name}_entry", tz, start, end))


INDEX_NY = session("new_york", NEW_YORK, time(8, 0), time(9, 30), time(13, 0))
FX_LONDON = session("london", LONDON, time(7, 0), time(8, 0), time(12, 0))
FX_NY = session("new_york", NEW_YORK, time(8, 0), time(8, 30), time(13, 0))
GROUPS = {                         # name: (markets that must agree, sessions)
    "indizes": (SYMBOLS, (INDEX_NY,)),
    "fx": (("EURUSD", "GBPUSD"), (FX_LONDON, FX_NY)),
    "gold": (("XAUUSD",), (FX_LONDON, FX_NY)),
}
LEVELS = {"x1": 1.0, "x1.5": 1.5, "x0": 0.0}
G: dict = {}


def run_group(signals: dict[str, list], markets: dict[str, Market]) -> pd.DataFrame:
    """One trade per session. A trade still open from the earlier session blocks the next one."""
    parts = []
    for name, sigs in signals.items():
        t = backtest(sigs, markets, CFG)
        if len(t):
            parts.append(t.assign(session=name))
    out = pd.concat(parts).sort_values("entry_time")
    before = out.groupby("day")["exit_time"].shift()
    return out[~(before > out["entry_time"])].reset_index(drop=True)


def random_pf(job: tuple[str, int]) -> float:
    group, seed = job
    g = G[group]
    r = [random_run(t, g["data"], g["markets"]["x1"], g["days"], seed, s)
         for s in g["sessions"] if len(t := g["trades"][g["trades"]["session"] == s.name])]
    return stats(pd.concat(r))["profit_factor"]


def main() -> None:
    start, end, min_trades = STEPS["step1"]
    days = trading_days(start, end)
    results = {}
    for name, (symbols, sessions) in GROUPS.items():
        m1 = {s: load_m1(s, str(start - pd.Timedelta(days=21)), str(end + pd.Timedelta(days=1))) for s in symbols}
        data = {s: IndexData(s, m1[s], CFG) for s in symbols}
        found = {s.name: all_signals(data, days, symbols, s) for s in sessions}
        markets = {k: {s: Market(s, m1[s], mult) for s in symbols} for k, mult in LEVELS.items()}
        results[name] = {k: run_group({n: f[0] for n, f in found.items()}, markets[k]) for k in LEVELS}
        G[name] = dict(data=data, markets=markets, days=days, sessions=sessions, trades=results[name]["x1"],
                       skipped={n: f[1] for n, f in found.items()})
    jobs = [(n, seed) for n in GROUPS for seed in range(RUNS)]
    with mp.get_context("fork").Pool() as pool:
        pfs = pool.map(random_pf, jobs, chunksize=5)

    lines = ["# TJR-Setup auf M15 und M5, 2019 bis 2023 (Erkundung, kein Beweis)", "",
             "| Gruppe | Trades | Treffer | Profitfaktor | bei 1,5x Kosten | ohne Kosten | Schnitt | ohne Kosten | Rückgang | "
             "besser als Zufall | Zufall Median | bestanden |", "| --- " * 12 + "|"]
    detail, summary = [], {}
    for name, r in results.items():
        t = r["x1"]
        s, s15, s0 = (stats(r[k]["r"]) for k in ("x1", "x1.5", "x0"))
        rnd = np.array([p for (n, _), p in zip(jobs, pfs) if n == name])
        beaten, dd = int((s["profit_factor"] > rnd).sum()), max_drawdown_pct(t["r"])
        passed = all([s["profit_factor"] >= 1.3, s15["profit_factor"] > 1.1, s["trades"] >= min_trades, dd < 10,
                      max_share_of_profit(t, "year") <= 0.5, beaten >= 95])
        summary[name] = dict(stats=s, stats_x15=s15, stats_x0=s0, dd=dd, beaten=beaten, passed=passed,
                             random_median=float(np.median(rnd)))
        lines.append(f"| {name} | {s['trades']} | {s['win_rate']:.0%} | {s['profit_factor']:.2f} | {s15['profit_factor']:.2f} | "
                     f"{s0['profit_factor']:.2f} | {s['avg_r']:+.3f}R | {s0['avg_r']:+.3f}R | {dd:.1f} % | {beaten} von {RUNS} | "
                     f"{np.median(rnd):.2f} | {'ja' if passed else 'nein'} |")
        detail += [f"## {name}", "", f"Handelstage {len(days)}, ohne genug Daten: {G[name]['skipped']}. "
                   f"Median Stop in M15-ATR: {(t['risk'] / t['atr']).median():.2f}, erstes Ziel {t['rr1'].median():.2f}R.", "", "```"]
        for by in ("year", "symbol", "session", "side", "exit_reason"):
            detail += [breakdown(t, by).round(3).to_string(), ""]
        detail += ["```", ""]
        t.to_csv(f"reports/tjr_m15_{name}.csv", index=False)
    text = "\n".join(lines + [""] + detail)
    Path("reports/tjr_m15.md").write_text(text, encoding="utf-8")
    Path("reports/tjr_m15.json").write_text(json.dumps(summary, indent=1))
    print(text)


if __name__ == "__main__":
    main()
