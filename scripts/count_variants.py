"""Compare candidate rule fixes by HOW MANY trades they give, 2019-2023.

    python scripts/count_variants.py

Prints orders and filled orders per variant, instrument and session.
It never prints profit, win rate or R: those stay unseen until phase 3,
so choosing a fix here cannot be fitted to results.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.backtest.engine import run_instrument  # noqa: E402
from smcbot.data.news import load_events  # noqa: E402
from smcbot.data.store import load_m1  # noqa: E402
from smcbot.strategy.config import COUNT_VARIANTS  # noqa: E402

SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD"]
START, END = date(2019, 1, 1), date(2023, 12, 31)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("reports/trade_counts.md"))
    args = ap.parse_args()
    news, _ = load_events(START, END)
    m1s = {s: load_m1(s, "2018-12-20", "2024-01-01", args.data_dir) for s in SYMBOLS}
    rows = []
    for cfg in COUNT_VARIANTS:
        for sym in SYMBOLS:
            t = run_instrument(sym, m1s[sym], cfg, news, start=START, end=END)
            for sess in ("london", "new_york"):
                part = t[t["session"] == sess] if len(t) else t
                placed = part[part["status"].isin(["filled", "expired", "cancelled_extreme", "cancelled_news"])] if len(part) else part
                rows.append({"variant": cfg.name, "symbol": sym, "session": sess,
                             "orders": len(placed), "filled": int((placed["status"] == "filled").sum()) if len(placed) else 0})
            print(f"{cfg.name} {sym} done", flush=True)
    df = pd.DataFrame(rows)
    tot = df.groupby("variant", sort=False)[["orders", "filled"]].sum()
    lines = ["# Trade counts 2019-2023 (no profit figures)", "", "| variant | orders | filled |", "| --- | --- | --- |"]
    lines += [f"| {v} | {r.orders} | {r.filled} |" for v, r in tot.iterrows()]
    lines += ["", "| variant | symbol | session | orders | filled |", "| --- | --- | --- | --- | --- |"]
    lines += [f"| {r.variant} | {r.symbol} | {r.session} | {r.orders} | {r.filled} |" for r in df.itertuples()]
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
