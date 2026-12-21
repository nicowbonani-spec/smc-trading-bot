"""Spec v4.1 (TJR 2026) on S&P 500 and Nasdaq 100.

    python scripts/run_tjr.py check-data              # no signals, no profit
    python scripts/run_tjr.py step1 --confirm-once    # 2019-2023
    python scripts/run_tjr.py step2 --confirm-once    # 2024-26, only if step 1 passed

Rules and pass criteria are fixed in the spec before the run. Each step writes
reports/tjr_v41_<step>.md and refuses to run again once that file exists.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.backtest.report import breakdown, max_share_of_profit, stats  # noqa: E402
from smcbot.backtest.tjr_test import (Market, all_signals, backtest, max_drawdown_pct, random_run,  # noqa: E402
                                      trading_days)
from smcbot.data.store import load_m1  # noqa: E402
from smcbot.strategy.tjr import SYMBOLS, WATCH, IndexData, TjrConfig  # noqa: E402

STEPS = {"step1": (date(2019, 1, 1), date(2023, 12, 31), 150), "step2": (date(2024, 1, 1), date(2026, 11, 30), 80)}
RUNS = 100
VIDEO_DAYS = {date(2026, 5, 26), date(2026, 5, 27), date(2026, 5, 28), date(2026, 5, 29), date(2026, 6, 1)}  # used to fix the rules


def load(start: date, end: date) -> dict[str, pd.DataFrame]:
    hi = str(end + pd.Timedelta(days=1))       # never load beyond the step's period
    lo = str(start - pd.Timedelta(days=21))    # warm-up for the H4 levels, if the store has it
    return {s: load_m1(s, lo, hi) for s in SYMBOLS}


def check_data() -> None:
    start, end, _ = STEPS["step1"]
    m1 = load(start, end)
    days = trading_days(start, end)
    for s in SYMBOLS:
        df = m1[s]
        rng = (df["high_bid"] - df["low_bid"]).to_numpy()
        t = df.index.as_unit("ns").asi8
        rows = []
        for d in days:
            a, b = (pd.Timestamp(x).as_unit("ns").value for x in WATCH.bounds_utc(d))
            i, j = np.searchsorted(t, [a, b])
            cov = (j - i) / 180
            seg = rng[i:j]
            mins = (t[i:j] - a) // 60_000_000_000
            # the opening bell: mean range of the 5 minutes after 09:30 against the 5 before,
            # and the same one hour earlier or later (would mean a clock error)
            def jump(m):
                x, y = seg[(mins >= m) & (mins < m + 5)], seg[(mins >= m - 5) & (mins < m)]
                return x.mean() / y.mean() if len(x) and len(y) and y.mean() > 0 else np.nan
            rows.append((d, cov, jump(90), jump(30), jump(145)))
        q = pd.DataFrame(rows, columns=["day", "cov", "j0930", "j0830", "j1025"])
        q["month"] = pd.to_datetime(q["day"]).dt.strftime("%m")
        q["year"] = pd.to_datetime(q["day"]).dt.year
        print(f"\n{s}: {len(df):,} minutes, {df.index.min()} to {df.index.max()}")
        print(q.groupby("year")["cov"].agg(["count", "mean", lambda x: (x >= 0.95).mean()]).round(3).to_string())
        print(q.groupby("month")[["j0930", "j0830", "j1025"]].median().round(2).to_string())
        us = pd.to_datetime(q["day"]).dt.tz_localize("America/New_York").map(lambda x: x.dst() != pd.Timedelta(0))
        eu = pd.to_datetime(q["day"]).dt.tz_localize("Europe/London").map(lambda x: x.dst() != pd.Timedelta(0))
        print("weeks with only the US on summer time:", q[us & ~eu][["j0930", "j0830", "j1025"]].median().round(2).to_dict())


def step(name: str) -> None:
    out = Path("reports") / f"tjr_v41_{name}.md"
    if out.exists():
        sys.exit(f"{out} exists: this step was already run once.")
    if name == "step2":
        first = Path("reports/tjr_v41_step1.json")
        if not first.exists() or not json.loads(first.read_text())["passed"]:
            sys.exit("Step 2 is locked: step 1 has not passed.")
    start, end, min_trades = STEPS[name]
    m1 = load(start, end)
    cfg = TjrConfig()
    data = {s: IndexData(s, m1[s], cfg) for s in SYMBOLS}
    markets = {s: Market(s, m1[s]) for s in SYMBOLS}
    markets15 = {s: Market(s, m1[s], 1.5) for s in SYMBOLS}
    days = [d for d in trading_days(start, end) if d not in VIDEO_DAYS]
    signals, skipped = all_signals(data, days)
    tr, tr15 = backtest(signals, markets, cfg), backtest(signals, markets15, cfg)
    s, s15 = stats(tr["r"]), stats(tr15["r"])
    rnd = np.array([stats(random_run(tr, data, markets, days, seed))["profit_factor"] for seed in range(RUNS)])
    dd, share = max_drawdown_pct(tr["r"]), max_share_of_profit(tr, "year")
    beaten = int((s["profit_factor"] > rnd).sum())
    checks = [
        ("Profitfaktor nach Kosten mindestens 1,3", s["profit_factor"] >= 1.3, f"{s['profit_factor']:.2f}"),
        ("Profitfaktor bei 1,5-fachen Kosten über 1,1", s15["profit_factor"] > 1.1, f"{s15['profit_factor']:.2f}"),
        (f"Mindestens {min_trades} Trades", s["trades"] >= min_trades, str(s["trades"])),
        ("Grösster Rückgang unter 10 % bei 0,5 % Risiko", dd < 10, f"{dd:.1f} %"),
        ("Kein Jahr über 50 % des Gewinns", share <= 0.5, f"{share:.0%}" if tr["r"].sum() > 0 else "kein Gewinn"),
        ("Besser als mindestens 95 von 100 Zufallsläufen", beaten >= 95, f"{beaten} von 100"),
    ]
    passed = all(c[1] for c in checks)
    lines = [f"# TJR 2026 v4.1, {name}: {start} bis {end}", "", f"**{'BESTANDEN' if passed else 'NICHT BESTANDEN'}**", "",
             "| Regel | Ergebnis | OK |", "| --- | --- | --- |"]
    lines += [f"| {a} | {v} | {'ja' if ok else 'nein'} |" for a, ok, v in checks]
    lines += ["", f"Handelstage {len(days)}, davon ohne genug Daten {skipped}.",
              f"Trefferquote {s['win_rate']:.1%}, Schnitt {s['avg_r']:+.3f}R, Summe {s['total_r']:+.1f}R. "
              f"Median erstes Ziel {tr['rr1'].median():.2f}R, Median Stop {tr['risk'].median():.1f} Punkte.",
              f"Zufall: Median-Profitfaktor {np.median(rnd):.2f}, 5 bis 95 %: {np.quantile(rnd, .05):.2f} bis {np.quantile(rnd, .95):.2f}.",
              ""]
    for by in ("year", "symbol", "side", "level", "exit_reason"):
        lines += [f"## Nach {by}", "", "```", breakdown(tr, by).round(3).to_string(), "```", ""]
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    tr.to_csv(out.with_suffix(".csv"), index=False)
    out.with_suffix(".json").write_text(json.dumps({"passed": passed, "stats": s, "stats15": s15, "dd": dd, "beaten": beaten}))
    print("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["check-data", "step1", "step2"])
    ap.add_argument("--confirm-once", action="store_true")
    args = ap.parse_args()
    if args.what == "check-data":
        check_data()
    elif not args.confirm_once:
        sys.exit("This test runs once. Add --confirm-once.")
    else:
        step(args.what)


if __name__ == "__main__":
    main()
