"""Redesign test: the 3 ideas of 19 Dec 2026 on all 7 pairs, in-sample 2019-2023.

    python scripts/run_ideas.py --confirm-once

Each idea (smcbot.strategy.config.IDEAS) gets the original phase 3 pass rules
on the 7-pair portfolio (PF >= 1.3, PF > 1.1 at costs x1.5, >= 150 trades,
max DD < 10%, no year or instrument > 50% of profit, PF at least 0.2 above
random entries). Rules fixed before the run. Writes reports/ideas_insample.md.
Out-of-sample years are never loaded.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.backtest.benchmark import random_trades  # noqa: E402
from smcbot.backtest.costs import COSTS  # noqa: E402
from smcbot.backtest.engine import RiskConfig, apply_portfolio, run_instrument  # noqa: E402
from smcbot.backtest.report import breakdown, pass_check, stats  # noqa: E402
from smcbot.data.candles import resample  # noqa: E402
from smcbot.data.news import load_events  # noqa: E402
from smcbot.data.store import load_m1  # noqa: E402
from smcbot.strategy.config import IDEAS  # noqa: E402

SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF"]
START, END = date(2019, 1, 1), date(2023, 12, 31)
LOAD_END = "2024-01-01"   # hard stop: never load out-of-sample data here


def table(df: pd.DataFrame) -> str:
    cols = ["trades", "win_rate", "avg_r", "total_r", "profit_factor"]
    head = "| | " + " | ".join(cols) + " |\n" + "| --- " * (len(cols) + 1) + "|"
    fmt = lambda c, v: str(int(v)) if c == "trades" else f"{v:.2f}"
    return "\n".join([head, *[f"| {k} | " + " | ".join(fmt(c, r[c]) for c in cols) + " |" for k, r in df.iterrows()]])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--confirm-once", action="store_true")
    ap.add_argument("--random-repeats", type=int, default=20)
    args = ap.parse_args()
    if not args.confirm_once:
        sys.exit("This is a one-time test. Add --confirm-once.")
    out_path = Path("reports/ideas_insample.md")
    if out_path.exists():
        sys.exit(f"{out_path} already exists: the ideas were already tested once.")
    news, news_note = load_events(START, END)
    m1s = {s: load_m1(s, "2018-12-20", LOAD_END, args.data_dir) for s in SYMBOLS}
    for s, df in m1s.items():
        if df.empty:
            sys.exit(f"no data for {s}")
    out = ["# Redesign test: 3 ideas, all 7 pairs, in-sample 2019-2023", "",
           "Rules fixed before the run (see script header and the spec change log).", "",
           f"News filter: {news_note}", ""]
    summary = []
    for cfg in IDEAS:
        res = {}
        for mult in (1.0, 1.5):
            trades = pd.concat([run_instrument(s, m1s[s], cfg, news, mult, START, END) for s in SYMBOLS], ignore_index=True)
            port = apply_portfolio(trades, RiskConfig(cost_mult=mult))
            res[mult] = (trades, port)
        trades, port = res[1.0]
        taken = port[port["taken"]].copy()
        taken["direction"] = taken["side"].map({1: "long", -1: "short"})
        s = stats(taken["r"])
        frames = {sym: resample(m1s[sym], cfg.structure_tf) for sym in SYMBOLS}
        pfs = []
        for seed in range(args.random_repeats):
            rnd = pd.concat([random_trades(trades[trades["symbol"] == sym], m1s[sym], frames[sym], COSTS[sym],
                                           cfg.exit_style, cfg.fixed_rr, seed) for sym in SYMBOLS])
            pfs.append(stats(rnd["r"])["profit_factor"] if len(rnd) else 0.0)
        rpf = float(pd.Series(pfs).median())
        port15 = res[1.5][1]
        checks = pass_check(taken, port15[port15["taken"]], port.attrs["max_dd_pct"], rpf)
        passed = all(ok for _, ok, _ in checks)
        summary.append(f"| {cfg.name} | {s['trades']} | {s['profit_factor']:.2f} | {rpf:.2f} | {'PASS' if passed else 'fail'} |")
        out += [f"## {cfg.name}", "",
                f"Trades {s['trades']}, win rate {s['win_rate']:.0%}, PF {s['profit_factor']:.2f}, total {s['total_r']:.1f}R, "
                f"max drawdown {port.attrs['max_dd_pct']:.1f}% at 0.5% risk, -7% pauses {port.attrs['pauses']}.", "",
                "By year", "", table(breakdown(taken, "year")), "",
                "By instrument", "", table(breakdown(taken, "symbol")), "",
                "By session", "", table(breakdown(taken, "session")), "",
                "By direction", "", table(breakdown(taken, "direction")), "",
                f"Random-entry benchmark: median PF {rpf:.2f} over {args.random_repeats} repeats.", "",
                "Pass check", "", "| criterion | pass | value |", "| --- | --- | --- |",
                *[f"| {n} | {'yes' if ok else 'NO'} | {v} |" for n, ok, v in checks], ""]
        print(f"{cfg.name}: {s['trades']} trades PF {s['profit_factor']:.2f} random {rpf:.2f} passed={passed}", flush=True)
    out[6:6] = ["## Summary", "", "| idea | trades | PF | random PF | result |", "| --- | --- | --- | --- | --- |", *summary, ""]
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
