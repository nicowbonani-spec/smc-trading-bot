"""The Nasdaq paper bot with live prices from MT5. Runs next to scripts/run_paper.py.

    python scripts/run_nasdaq_paper.py

MT5 must be open and logged in. No order is ever sent to MT5. The bot keeps its
own account in data/live.db (mode "nasdaq", in the dashboard under Konto:
Nasdaq-Bot). Safe to stop with Ctrl+C and to restart.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.live.db import DB  # noqa: E402
from smcbot.live.feed import MT5Feed  # noqa: E402
from smcbot.live.nasdaq import MODE, NasdaqRunner  # noqa: E402


def log(db: DB, bot: str, kind: str, message: str):
    print(f"{pd.Timestamp.now():%d.%m. %H:%M:%S} {message}", flush=True)
    try:
        db.event(pd.Timestamp.now(tz="UTC"), MODE, bot, kind, message)
    except Exception as e:           # journal busy: the bot must keep running
        db.con.rollback()
        print(f"  (nicht ins Journal geschrieben: {e!r})", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="USTEC", help="Name des Nasdaq 100 in MT5")
    ap.add_argument("--db", default="data/live.db")
    ap.add_argument("--every", type=float, default=10.0, help="Sekunden zwischen zwei Schritten")
    args = ap.parse_args()
    db = DB(args.db)
    feed = MT5Feed([args.symbol])
    print(f"Nasdaq-Bot (Paper). Kurse von {feed.describe()}, {args.symbol}. {feed.clock_note}.")
    bot = NasdaqRunner(db, feed, args.symbol)
    bot.start()
    print("Läuft. Stoppen mit Ctrl+C.", flush=True)
    status, error = None, None
    try:
        while True:
            try:
                now_status, error = bot.step(), None
                if now_status != status:
                    print(f"{pd.Timestamp.now():%d.%m. %H:%M:%S} Trade heute: {now_status or 'keiner'}", flush=True)
                    status = now_status
            except Exception as e:
                if repr(e) != error:       # write a lasting problem down once, not every 10 seconds
                    error = repr(e)
                    log(db, "health", "error", f"Fehler im Nasdaq-Bot: {error}")
            time.sleep(args.every)
    except KeyboardInterrupt:
        log(db, "tracker", "stop", "Nasdaq-Bot gestoppt (Ctrl+C)")


if __name__ == "__main__":
    main()
