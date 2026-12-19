"""Phase 2: find all baseline setups in the in-sample years and build the Setup Review data.

    python scripts/find_setups.py

Writes
    reports/setups_insample.csv     every setup the bot found, with skip reasons
    reports/setups_summary.md       counts per instrument, year and skip reason
    reports/setup_review.json       50 random setups with their charts (no outcomes)

Deliberately NO profit numbers: results are only looked at in phase 3, after
the Setup Review has shown that the bot finds the setups you mean.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.data.candles import resample  # noqa: E402
from smcbot.data.news import load_events  # noqa: E402
from smcbot.data.quality import gap_periods  # noqa: E402
from smcbot.data.store import load_m1  # noqa: E402
from smcbot.review.sample import choose, package  # noqa: E402
from smcbot.strategy.config import BASELINE  # noqa: E402
from smcbot.strategy.detector import Detector  # noqa: E402

SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD"]


def md(df: pd.DataFrame) -> str:
    """Small Markdown table without extra packages."""
    df = df.reset_index()
    head = "| " + " | ".join(map(str, df.columns)) + " |"
    sep = "| " + " | ".join("---" for _ in df.columns) + " |"
    body = ["| " + " | ".join(map(str, r)) + " |" for r in df.itertuples(index=False)]
    return "\n".join([head, sep, *body])
START, END = date(2019, 1, 1), date(2023, 12, 31)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("reports"))
    ap.add_argument("-n", type=int, default=50)
    args = ap.parse_args()
    args.out.mkdir(exist_ok=True)
    news, news_note = load_events(START, END)
    all_setups, rows, frames = [], [], {}
    for sym in SYMBOLS:
        m1 = load_m1(sym, "2018-12-20", "2024-01-01", args.data_dir)
        m15 = resample(m1, "M15")
        gaps = gap_periods(m1, sym)
        setups = Detector(sym, m15, BASELINE, news).run(START, END)
        for s in setups:
            if s.skip_reason is None and any(g0 < s.expiry and g1 > s.breach_time for g0, g1 in gaps):
                s.skip_reason = "data_gap"
        frames[sym] = m15
        all_setups += setups
        rows += [s.to_dict() for s in setups]
        ok = sum(s.skip_reason is None for s in setups)
        print(f"{sym}: {len(setups)} candidates, {ok} orders")
    df = pd.DataFrame(rows)
    df.to_csv(args.out / "setups_insample.csv", index=False)

    valid = df[df["skip_reason"].isna()].copy()
    valid["year"] = pd.to_datetime(valid["order_time"], utc=True).dt.year
    lines = ["# Setups found, in-sample 2019-2023 (baseline)", "",
             f"News filter: {news_note}", "",
             "## Orders per instrument and year", "",
             md(valid.pivot_table(index="symbol", columns="year", values="entry", aggfunc="count", fill_value=0)), "",
             "## Orders per session and direction", "",
             md(valid.groupby(["symbol", "session", "side"]).size().rename("orders").to_frame()), "",
             "## Why candidates were skipped", "",
             md(df["skip_reason"].fillna("order placed").value_counts().rename("count").to_frame()), "",
             "No profit figures on purpose: those come in phase 3, after the Setup Review."]
    (args.out / "setups_summary.md").write_text("\n".join(lines), encoding="utf-8")

    picked = choose(all_setups, args.n)
    data = [package(s, frames[s.symbol]) for s in picked]
    (args.out / "setup_review.json").write_text(json.dumps(data), encoding="utf-8")
    print(f"total orders: {len(valid)}; review sample: {len(data)} -> {args.out / 'setup_review.json'}")


if __name__ == "__main__":
    main()
