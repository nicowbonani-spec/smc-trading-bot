"""Phase 3: the 6 pre-defined in-sample runs (2019-2023). Run only after Gate 2.

    python scripts/run_phase3.py --gate2-passed

Writes reports/phase3_insample.md: per run the stats after costs, with costs
x1.5, by year / instrument / direction, the random-entry benchmark for the
baseline, and the fixed pass check. Out-of-sample years are never loaded.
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
from smcbot.strategy.config import RUNS  # noqa: E402

SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD"]
START, END = date(2019, 1, 1), date(2023, 12, 31)
LOAD_END = "2024-01-01"   # hard stop: never load out-of-sample data here


def table(df: pd.DataFrame) -> str:
    df = df.copy()
    cols = ["trades", "win_rate", "avg_r", "total_r", "profit_factor"]
    head = "| | " + " | ".join(cols) + " |\n" + "| --- " * (len(cols) + 1) + "|"
    fmt = lambda c, v: str(int(v)) if c == "trades" else f"{v:.2f}"
    body = [f"| {k} | " + " | ".join(fmt(c, r[c]) for c in cols) + " |" for k, r in df.iterrows()]
    return "\n".join([head, *body])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--gate2-passed", action="store_true", help="confirm the Setup Review reached 80%%")
    ap.add_argument("--random-repeats", type=int, default=20)
    args = ap.parse_args()
    if not args.gate2_passed:
        sys.exit("Phase 3 runs only after Gate 2. Add --gate2-passed once the Setup Review passed.")
    news, news_note = load_events(START, END)
    m1s = {s: load_m1(s, "2018-12-20", LOAD_END, args.data_dir) for s in SYMBOLS}
    out = ["# Phase 3: in-sample 2019-2023, 6 pre-defined runs", "", f"News filter: {news_note}", ""]
    base_taken = None
    for cfg in RUNS:
        res = {}
        for mult in (1.0, 1.5):
            trades = pd.concat([run_instrument(s, m1s[s], cfg, news, mult, START, END) for s in SYMBOLS], ignore_index=True)
            port = apply_portfolio(trades, RiskConfig(cost_mult=mult))
            res[mult] = (trades, port)
        trades, port = res[1.0]
        taken = port[port["taken"]].copy()
        taken["direction"] = taken["side"].map({1: "long", -1: "short"})
        s = stats(taken["r"])
        out += [f"## {cfg.name}", "",
                f"Trades {s['trades']}, win rate {s['win_rate']:.0%}, PF {s['profit_factor']:.2f}, "
                f"total {s['total_r']:.1f}R, max drawdown {port.attrs['max_dd_pct']:.1f}% at 0.5% risk, "
                f"-7% pauses {port.attrs['pauses']}.", "",
                "By year", "", table(breakdown(taken, "year")), "",
                "By instrument", "", table(breakdown(taken, "symbol")), "",
                "By direction", "", table(breakdown(taken, "direction")), ""]
        random_pf = None
        if cfg.name == "baseline":
            base_taken = taken
            pfs = []
            for seed in range(args.random_repeats):
                rnd = pd.concat([random_trades(trades[trades["symbol"] == sym], m1s[sym], resample(m1s[sym], "M15"),
                                               COSTS[sym], cfg.exit_style, cfg.fixed_rr, seed) for sym in SYMBOLS])
                pfs.append(stats(rnd["r"])["profit_factor"] if len(rnd) else 0.0)
            random_pf = float(pd.Series(pfs).median())
            out += [f"Random-entry benchmark: median PF {random_pf:.2f} over {args.random_repeats} repeats.", ""]
        port15 = res[1.5][1]
        checks = pass_check(taken, port15[port15["taken"]], port.attrs["max_dd_pct"], random_pf)
        out += ["Pass check", "", "| criterion | pass | value |", "| --- | --- | --- |"]
        out += [f"| {n} | {'yes' if ok else 'NO'} | {v} |" for n, ok, v in checks]
        out.append("")
        print(f"{cfg.name}: {s['trades']} trades", flush=True)
    Path("reports").mkdir(exist_ok=True)
    Path("reports/phase3_insample.md").write_text("\n".join(out), encoding="utf-8")
    print("wrote reports/phase3_insample.md")


if __name__ == "__main__":
    main()
