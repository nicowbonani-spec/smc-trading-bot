"""Step 1 gate: drive the live pipeline with old data and compare with the backtest.

    python scripts/run_replay.py                 # 2023, XAUUSD EURUSD GBPUSD
    python scripts/run_replay.py --start 2023-03-01 --end 2023-04-01

Writes everything into data/live.db (mode "replay"), so the dashboard can show
it, and reports/replay_check.md. Gate: replay setups = backtest setups (100%).
2023 is in-sample data that was already used; 2024-2026 stay untouched.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.data.news import load_events  # noqa: E402
from smcbot.data.store import load_m1  # noqa: E402
from smcbot.live.db import DB  # noqa: E402
from smcbot.live.replay import compare_with_backtest, run_replay  # noqa: E402
from smcbot.strategy.config import BASELINE  # noqa: E402

SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default="2024-01-01")
    ap.add_argument("--db", default="data/live.db")
    args = ap.parse_args()
    if pd.Timestamp(args.end) > pd.Timestamp("2024-01-01"):
        sys.exit("2024-2026 bleiben unberührt: --end darf nicht nach 2024-01-01 liegen.")
    warm = (pd.Timestamp(args.start) - pd.Timedelta(days=35)).strftime("%Y-%m-%d")
    m1 = {s: load_m1(s, warm, args.end) for s in SYMBOLS}
    news, news_note = load_events(pd.Timestamp(warm).date(), pd.Timestamp(args.end).date())
    db = DB(args.db)
    t = time.time()

    def progress(i, n, ts):
        if i % 500 == 0:
            print(f"  {ts:%Y-%m-%d} ({i}/{n})", flush=True)

    counts = run_replay(db, m1, args.start, args.end, BASELINE, news=news, progress=progress)
    cmp = compare_with_backtest(db, m1, args.start, args.end, BASELINE, news=news)
    ok = not cmp["only_batch"] and not cmp["only_replay"]
    lines = [f"# Replay-Check {args.start} bis {args.end}", "",
             f"Strategie: {BASELINE.name}, Märkte: {', '.join(SYMBOLS)}, Laufzeit {time.time() - t:.0f} s",
             f"News-Filter: {news_note}", "",
             f"- Setups im Backtest: {cmp['batch']}", f"- Setups im Replay: {cmp['replay']}",
             f"- Gleich: {cmp['both']} ({cmp['match']:.1%})",
             f"- Freigegeben: {counts['approved']}, abgelehnt: {counts['vetoed']}, Regel-Filter: {counts['skipped']}",
             "", f"**Prüfpunkt Schritt 1: {'BESTANDEN' if ok else 'NICHT BESTANDEN'}**", ""]
    for name in ("only_batch", "only_replay"):
        if cmp[name]:
            lines += [f"## Nur im {'Backtest' if name == 'only_batch' else 'Replay'}", ""]
            lines += [f"- {k}" for k in cmp[name][:50]] + [""]
    Path("reports").mkdir(exist_ok=True)
    Path("reports/replay_check.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
