"""Step 2: the bot's own paper account with live prices from MT5.

    python scripts/run_paper.py                      # live, MT5 must be open and logged in (any demo login)
    python scripts/run_paper.py --test-from 2023-06-05 --test-days 5   # fast dry run on stored 2023 data

Live: checks for new bars every 10 seconds until you press Ctrl+C. No order
is ever sent to MT5; MT5 only delivers prices. Results go to data/live.db
(mode "paper") and show up in the dashboard. Safe to stop and restart.
The dry run writes to mode "paper_test" so it never mixes with the real paper account.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.backtest.engine import RiskConfig  # noqa: E402
from smcbot.data.news import load_events  # noqa: E402
from smcbot.live.db import DB  # noqa: E402
from smcbot.live.runner import LiveRunner  # noqa: E402
from smcbot.strategy.config import BASELINE  # noqa: E402

SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD"]


def news_for(start: pd.Timestamp, end: pd.Timestamp):
    news, note = load_events(start.date(), end.date())
    return news, note


def dry_run(args, db):
    from smcbot.data.store import load_m1
    from smcbot.live.feed import HistoricalFeed
    start = pd.Timestamp(args.test_from, tz="UTC")
    end = start + pd.Timedelta(days=args.test_days)
    if end > pd.Timestamp("2024-01-01", tz="UTC"):
        sys.exit("2024-2026 bleiben unberührt: Testlauf nur bis Ende 2023.")
    m1 = {s: load_m1(s, (start - pd.Timedelta(days=40)).strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"))
          for s in SYMBOLS}
    news, note = news_for(start - pd.Timedelta(days=40), end)
    db.clear_mode("paper_test")
    feed = HistoricalFeed(m1, start)
    r = LiveRunner(db, feed, SYMBOLS, BASELINE, RiskConfig(), news, mode="paper_test")
    r.start()
    t = time.time()
    while feed.now() < end:
        feed.advance(pd.Timedelta(minutes=1))
        r.step()
    rows = db.rows("SELECT status, count(*) n, round(sum(coalesce(pnl_pct,0)),2) pnl FROM trades "
                   "WHERE mode='paper_test' GROUP BY status")
    print(f"Testlauf {start:%Y-%m-%d} + {args.test_days} Tage in {time.time() - t:.0f} s. News: {note}")
    for x in rows:
        print(f"  {x['status']}: {x['n']} (Konto {x['pnl']:+}%)")


def live(args, db):
    from smcbot.live.feed import MT5Feed
    feed = MT5Feed(SYMBOLS)
    now = feed.now()
    news, note = news_for(now - pd.Timedelta(days=40), now + pd.Timedelta(days=400))
    print(f"Kurse von {feed.describe()}. {feed.clock_note}. News: {note}")
    r = LiveRunner(db, feed, SYMBOLS, BASELINE, RiskConfig(), news, mode="paper")
    r.start()
    print("Läuft. Stoppen mit Ctrl+C.")
    while True:
        try:
            info = r.step()
            if info["setups"]:
                print(f"{feed.now():%H:%M:%S} UTC: {info['setups']} neue Setups, {info['open']} offene Orders")
        except KeyboardInterrupt:
            raise
        except Exception as e:      # keep running, but log it
            db.event(feed.now(), "paper", "health", "error", f"Fehler im Runner: {e!r}")
            print(f"Fehler: {e!r}")
        time.sleep(args.every)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/live.db")
    ap.add_argument("--every", type=float, default=10.0, help="Sekunden zwischen zwei Schritten")
    ap.add_argument("--test-from", help="Testlauf mit gespeicherten Daten ab diesem Datum (bis Ende 2023)")
    ap.add_argument("--test-days", type=int, default=5)
    args = ap.parse_args()
    db = DB(args.db)
    try:
        dry_run(args, db) if args.test_from else live(args, db)
    except KeyboardInterrupt:
        db.event(pd.Timestamp.now(tz="UTC"), "paper", "tracker", "stop", "Gestoppt (Ctrl+C)")
        print("Gestoppt.")


if __name__ == "__main__":
    main()
