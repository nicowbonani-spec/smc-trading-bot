"""Research test: 4 strategies from the literature, in-sample 2019-2023. Run once.

    python scripts/run_research.py --confirm-once

Rules are fixed in smcbot/research/candidates.py (written 19 Dec 2026 before
any run). Each candidate is judged with the original phase 3 pass rules on a
portfolio at 0.5% risk per trade (same risk manager), plus a random-direction
benchmark: the same trades at the same times with a coin-flip direction.
Writes reports/research_insample.md. Out-of-sample years are never loaded.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.backtest.costs import COSTS  # noqa: E402
from smcbot.backtest.engine import RiskConfig, apply_portfolio  # noqa: E402
from smcbot.backtest.fills import Bars  # noqa: E402
from smcbot.backtest.report import breakdown, pass_check, stats  # noqa: E402
from smcbot.data.store import load_m1  # noqa: E402
from smcbot.research import candidates as C  # noqa: E402

START, END = date(2019, 1, 1), date(2023, 12, 31)
LOAD_START, LOAD_END = "2018-09-01", "2024-01-01"   # never load out-of-sample data


def table(df: pd.DataFrame) -> str:
    cols = ["trades", "win_rate", "avg_r", "total_r", "profit_factor"]
    head = "| | " + " | ".join(cols) + " |\n" + "| --- " * (len(cols) + 1) + "|"
    fmt = lambda c, v: str(int(v)) if c == "trades" else f"{v:.2f}"
    return "\n".join([head, *[f"| {k} | " + " | ".join(fmt(c, r[c]) for c in cols) + " |" for k, r in df.iterrows()]])


def build(name, m1s):
    if name == "C1_trend_donchian":
        return {s: C.plans_trend(s, m1s[s], START, END) for s in C.ALL}
    if name == "C2_fx_fix_reversal":
        return {s: C.plans_fix(s, m1s[s], START, END) for s in C.FX}
    if name == "C3_london_breakout":
        return {s: C.plans_breakout(s, m1s[s], START, END) for s in C.ALL}
    if name == "C4_gold_overnight":
        return {"XAUUSD": C.plans_gold(m1s["XAUUSD"], START, END)}
    raise ValueError(name)


def run(plans, bars, mult, seed=None):
    parts = [C.run_plans(p, bars[s], C_COSTS[s], mult, seed) for s, p in plans.items()]
    parts = [p for p in parts if len(p)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


C_COSTS = COSTS


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--confirm-once", action="store_true")
    ap.add_argument("--random-repeats", type=int, default=20)
    ap.add_argument("--out", type=Path, default=Path("reports/research_insample.md"))
    args = ap.parse_args()
    if not args.confirm_once:
        sys.exit("This is a one-time test. Add --confirm-once.")
    if args.out.exists():
        sys.exit(f"{args.out} already exists: already run once.")
    m1s = {s: load_m1(s, LOAD_START, LOAD_END, args.data_dir) for s in C.ALL}
    bars = {s: Bars(m1s[s]) for s in C.ALL}
    out = ["# Research test: 4 strategies from the literature, in-sample 2019-2023", "",
           "Rules fixed before the run (smcbot/research/candidates.py).", ""]
    summary = []
    for name in ["C1_trend_donchian", "C2_fx_fix_reversal", "C3_london_breakout", "C4_gold_overnight"]:
        plans = build(name, m1s)
        trades = run(plans, bars, 1.0)
        trades15 = run(plans, bars, 1.5)
        trades05 = run(plans, bars, 0.5)    # information only: slippage, commission and swap x0.5
        port, port15 = apply_portfolio(trades), apply_portfolio(trades15, RiskConfig(cost_mult=1.5))
        taken, taken15 = port[port["taken"]].copy(), port15[port15["taken"]]
        taken["direction"] = taken["side"].map({1: "long", -1: "short"})
        s = stats(taken["r"])
        reps = args.random_repeats if name != "C2_fx_fix_reversal" else max(3, args.random_repeats // 4)
        pfs = []
        if name != "C4_gold_overnight":
            for seed in range(reps):
                rnd = run(plans, bars, 1.0, seed)
                pfs.append(stats(apply_portfolio(rnd).query("taken")["r"])["profit_factor"] if len(rnd) else 0.0)
            rpf = float(pd.Series(pfs).median())
            bench = f"Random-direction benchmark (same times and exits): median PF {rpf:.2f} over {reps} repeats."
        else:
            day = C.run_plans(C.plans_gold(m1s["XAUUSD"], START, END, day_version=True), bars["XAUUSD"], COSTS["XAUUSD"])
            rpf = stats(apply_portfolio(day).query("taken")["r"])["profit_factor"] if len(day) else 0.0
            bench = (f"Comparison, the same long held in US day hours (08:00 London-16:00 NY): "
                     f"{len(day)} trades, PF {rpf:.2f}, avg gross move {day['move_bp'].mean():.1f} bp.")
        checks = pass_check(taken, taken15, port.attrs["max_dd_pct"], rpf)
        passed = all(ok for _, ok, _ in checks)
        summary.append(f"| {name} | {s['trades']} | {s['profit_factor']:.2f} | {rpf:.2f} | "
                       f"{port.attrs['max_dd_pct']:.1f}% | {'PASS' if passed else 'fail'} |")
        out += [f"## {name}", "",
                f"Trades {s['trades']} (of {len(trades)} signals; rest vetoed by the risk manager), win rate {s['win_rate']:.0%}, "
                f"PF {s['profit_factor']:.2f}, total {s['total_r']:.1f}R, avg gross move {taken['move_bp'].mean():.2f} bp, "
                f"max drawdown {port.attrs['max_dd_pct']:.1f}% at 0.5% risk, -7% pauses {port.attrs['pauses']}.", "",
                "By year", "", table(breakdown(taken, "year")), "",
                "By instrument", "", table(breakdown(taken, "symbol")), "",
                "By session", "", table(breakdown(taken, "session")), "",
                "By direction", "", table(breakdown(taken, "direction")), "",
                bench, "",
                f"Information only, slippage/commission/swap x0.5 (spread unchanged): PF "
                f"{stats(apply_portfolio(trades05, RiskConfig(cost_mult=0.5)).query('taken')['r'])['profit_factor']:.2f}.", "",
                "Pass check", "", "| criterion | pass | value |", "| --- | --- | --- |",
                *[f"| {n} | {'yes' if ok else 'NO'} | {v} |" for n, ok, v in checks], ""]
        print(f"{name}: {s['trades']} trades PF {s['profit_factor']:.2f} bench {rpf:.2f} passed={passed}", flush=True)
    out[4:4] = ["## Summary", "", "| strategy | trades | PF | benchmark PF | max DD | result |",
                "| --- | --- | --- | --- | --- | --- |", *summary, ""]
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
