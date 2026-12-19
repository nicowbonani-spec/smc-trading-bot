"""One-time test of the weekly trend system on 2011-2018 (warm-up 2009-2010).

    python scripts/run_trend.py --confirm-once

Rules and pass criteria: smcbot/research/trend_weekly.py (fixed 19 Dec 2026).
Writes reports/trend_2011_2018.md. Never loads data from 2019 or later.
"""
from __future__ import annotations

import argparse
import gc
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.data.store import load_m1  # noqa: E402
from smcbot.research import trend_weekly as T  # noqa: E402

LOAD_START, LOAD_END = "2009-01-01", "2019-01-01"
START, END = "2011-01-01", "2018-12-31"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--confirm-once", action="store_true")
    ap.add_argument("--random-repeats", type=int, default=100)
    ap.add_argument("--out", type=Path, default=Path("reports/trend_2011_2018.md"))
    args = ap.parse_args()
    if not args.confirm_once:
        sys.exit("This is a one-time test. Add --confirm-once.")
    if args.out.exists():
        sys.exit(f"{args.out} already exists: already run once.")
    tables, dropped = {}, []
    for s in T.UNIVERSE:
        try:
            m1 = load_m1(s, LOAD_START, LOAD_END, args.data_dir)
        except FileNotFoundError:
            dropped.append(s)
            continue
        tables[s] = T.daily_table(s, m1)
        first = tables[s].index.min()
        print(f"{s}: {len(tables[s])} days from {first}", flush=True)
        del m1
        gc.collect()
    res = T.backtest(tables, START, END)
    res15 = T.backtest(tables, START, END, cost_mult=1.5)
    rnd = [T.backtest(tables, START, END, random_seed=k)["sharpe"] for k in range(args.random_repeats)]
    rnd_med = float(np.median(rnd))
    contrib = res["contrib"]
    share_pos = float((contrib > 0).mean())
    checks = [
        ("Net Sharpe >= 0.4", res["sharpe"] >= 0.4, f"{res['sharpe']:.2f}"),
        ("Sharpe > 0.2 with costs x1.5", res15["sharpe"] > 0.2, f"{res15['sharpe']:.2f}"),
        ("Max drawdown < 10%", res["max_dd"] < 0.10, f"{res['max_dd']:.1%}"),
        (">= 60% of markets positive", share_pos >= 0.6, f"{share_pos:.0%} ({int((contrib > 0).sum())} of {len(contrib)})"),
        ("Sharpe >= random + 0.2", res["sharpe"] >= rnd_med + 0.2, f"{res['sharpe']:.2f} vs {rnd_med:.2f}"),
    ]
    passed = all(ok for _, ok, _ in checks)
    out = ["# Weekly trend system, one-time test 2011-2018", "",
           f"Markets used: {', '.join(res['markets'])}. Dropped (no data): {', '.join(dropped) or 'none'}.", "",
           f"Net Sharpe {res['sharpe']:.2f}, yearly return {res['cagr']:.1%}, yearly volatility {res['vol']:.1%}, "
           f"max drawdown {res['max_dd']:.1%}, end equity x{res['final']:.3f}. "
           f"Would have hit the -8% bot stop: {'YES' if res['stop_flag'] else 'no'}.", "",
           f"Costs x1.5: Sharpe {res15['sharpe']:.2f}, yearly return {res15['cagr']:.1%}, max DD {res15['max_dd']:.1%}.", "",
           f"Random weekly signs, same sizes ({args.random_repeats} runs): median Sharpe {rnd_med:.2f}, "
           f"90th percentile {np.percentile(rnd, 90):.2f}.", "",
           "By year (net return)", "", "| year | return |", "| --- | --- |",
           *[f"| {y} | {v:.1%} |" for y, v in res["by_year"].items()], "",
           "By market (net contribution, % of starting equity)", "", "| market | contribution |", "| --- | --- |",
           *[f"| {s} | {v:.2%} |" for s, v in contrib.sort_values(ascending=False).items()], "",
           "Pass check", "", "| criterion | pass | value |", "| --- | --- | --- |",
           *[f"| {n} | {'yes' if ok else 'NO'} | {v} |" for n, ok, v in checks], "",
           "## Result", "", "PASSES: next is ONE run on 2024-2026." if passed else "Does NOT pass.", ""]
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text("\n".join(out), encoding="utf-8")
    print(f"Sharpe {res['sharpe']:.2f} DD {res['max_dd']:.1%} random {rnd_med:.2f} passed={passed}")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
