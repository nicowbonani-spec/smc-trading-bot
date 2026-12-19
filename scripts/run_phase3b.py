"""Phase 3b: spec v2 (v1.1 + H1 EMA50 bias) on fresh pairs, 2019-2023. Run once.

    python scripts/run_phase3b.py --confirm-once

Rules fixed on 19 Dec 2026, BEFORE any data of the new pairs was tested:
  Test A, new pairs only (USDJPY, AUDUSD, USDCAD, USDCHF):
    PF >= 1.3 after costs, PF > 1.1 with costs x1.5, at least 80 trades,
    no pair > 50% of profit, PF at least 0.2 above random entries.
  Test B, all 7 pairs as one portfolio: every phase 3 rule
    (PF >= 1.3, PF > 1.1 at costs x1.5, >= 150 trades, max DD < 10%,
    no year or instrument > 50% of profit).
Spec v2 passes only if A and B both pass. No rule changes afterwards.
Writes reports/phase3b_fresh_pairs.md. Out-of-sample years are never loaded.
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
from smcbot.backtest.report import breakdown, max_share_of_profit, pass_check, stats  # noqa: E402
from smcbot.data.candles import resample  # noqa: E402
from smcbot.data.news import load_events  # noqa: E402
from smcbot.data.store import load_m1  # noqa: E402
from smcbot.strategy.config import SPEC_V2  # noqa: E402

OLD = ["XAUUSD", "EURUSD", "GBPUSD"]
NEW = ["USDJPY", "AUDUSD", "USDCAD", "USDCHF"]
START, END = date(2019, 1, 1), date(2023, 12, 31)
LOAD_END = "2024-01-01"   # hard stop: never load out-of-sample data here


def table(df: pd.DataFrame) -> str:
    cols = ["trades", "win_rate", "avg_r", "total_r", "profit_factor"]
    head = "| | " + " | ".join(cols) + " |\n" + "| --- " * (len(cols) + 1) + "|"
    fmt = lambda c, v: str(int(v)) if c == "trades" else f"{v:.2f}"
    return "\n".join([head, *[f"| {k} | " + " | ".join(fmt(c, r[c]) for c in cols) + " |" for k, r in df.iterrows()]])


def section(title: str, taken: pd.DataFrame, port: pd.DataFrame) -> list[str]:
    s = stats(taken["r"])
    taken = taken.assign(direction=taken["side"].map({1: "long", -1: "short"}))
    return [f"## {title}", "",
            f"Trades {s['trades']}, win rate {s['win_rate']:.0%}, PF {s['profit_factor']:.2f}, total {s['total_r']:.1f}R, "
            f"max drawdown {port.attrs['max_dd_pct']:.1f}% at 0.5% risk, -7% pauses {port.attrs['pauses']}.", "",
            "By year", "", table(breakdown(taken, "year")), "",
            "By instrument", "", table(breakdown(taken, "symbol")), "",
            "By direction", "", table(breakdown(taken, "direction")), ""]


def checks_md(checks) -> list[str]:
    return ["Pass check", "", "| criterion | pass | value |", "| --- | --- | --- |",
            *[f"| {n} | {'yes' if ok else 'NO'} | {v} |" for n, ok, v in checks], ""]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--confirm-once", action="store_true", help="this test is run exactly once")
    ap.add_argument("--random-repeats", type=int, default=20)
    args = ap.parse_args()
    if not args.confirm_once:
        sys.exit("Phase 3b is a one-time test. Add --confirm-once.")
    out_path = Path("reports/phase3b_fresh_pairs.md")
    if out_path.exists():
        sys.exit(f"{out_path} already exists: phase 3b was already run once.")
    cfg = SPEC_V2
    news, news_note = load_events(START, END)
    m1s = {s: load_m1(s, "2018-12-20", LOAD_END, args.data_dir) for s in OLD + NEW}
    for s, df in m1s.items():
        if df.empty:
            sys.exit(f"no data for {s}: fetch and import it first")
    raw = {mult: {s: run_instrument(s, m1s[s], cfg, news, mult, START, END) for s in OLD + NEW} for mult in (1.0, 1.5)}

    def portfolio(symbols, mult):
        port = apply_portfolio(pd.concat([raw[mult][s] for s in symbols], ignore_index=True), RiskConfig(cost_mult=mult))
        return port, port[port["taken"]].copy()

    out = ["# Phase 3b: spec v2 on fresh pairs, in-sample 2019-2023", "",
           "Spec v2 = spec v1.1 + H1 EMA50 bias. Rules fixed before the run (see script header).", "",
           f"News filter: {news_note}", ""]

    # Test A: new pairs only
    portA, takenA = portfolio(NEW, 1.0)
    _, takenA15 = portfolio(NEW, 1.5)
    pfs = []
    for seed in range(args.random_repeats):
        rnd = pd.concat([random_trades(raw[1.0][s], m1s[s], resample(m1s[s], "M15"), COSTS[s],
                                       cfg.exit_style, cfg.fixed_rr, seed) for s in NEW])
        pfs.append(stats(rnd["r"])["profit_factor"] if len(rnd) else 0.0)
    rpf = float(pd.Series(pfs).median())
    sA, sA15 = stats(takenA["r"]), stats(takenA15["r"])
    checksA = [
        ("Profit factor >= 1.3 after costs", sA["profit_factor"] >= 1.3, f"{sA['profit_factor']:.2f}"),
        ("Profit factor > 1.1 with costs x1.5", sA15["profit_factor"] > 1.1, f"{sA15['profit_factor']:.2f}"),
        ("At least 80 trades", sA["trades"] >= 80, str(sA["trades"])),
        ("No pair > 50% of profit", max_share_of_profit(takenA, "symbol") <= 0.5, f"{max_share_of_profit(takenA, 'symbol'):.0%}"),
        ("Clearly better than random entries", sA["profit_factor"] >= rpf + 0.2, f"{sA['profit_factor']:.2f} vs {rpf:.2f}"),
    ]
    out += section("Test A: new pairs only", takenA, portA)
    out += [f"Random-entry benchmark: median PF {rpf:.2f} over {args.random_repeats} repeats.", ""] + checks_md(checksA)

    # Test B: all 7 pairs
    portB, takenB = portfolio(OLD + NEW, 1.0)
    _, takenB15 = portfolio(OLD + NEW, 1.5)
    checksB = pass_check(takenB, takenB15, portB.attrs["max_dd_pct"])
    out += section("Test B: all 7 pairs", takenB, portB) + checks_md(checksB)

    passed = all(ok for _, ok, _ in checksA) and all(ok for _, ok, _ in checksB)
    out += ["## Result", "", "Spec v2 PASSES phase 3b." if passed else "Spec v2 does NOT pass phase 3b.", ""]
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text("\n".join(out), encoding="utf-8")
    print(f"A: {sA['trades']} trades PF {sA['profit_factor']:.2f}; B: {len(takenB)} trades; passed={passed}")
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
