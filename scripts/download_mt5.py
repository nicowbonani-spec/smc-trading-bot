"""Download M1 history from the running MT5 terminal into data/m1/.

Usage (Windows, MT5 open and logged in):
    python scripts/download_mt5.py --symbols XAUUSD EURUSD GBPUSD --start 2019-01-01 --end 2026-11-30

Before downloading, raise MT5's history limit: Tools > Options > Charts >
"Max. bars in history" = Unlimited, then restart MT5.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.data.mt5_history import check_clock, connect, download_m1, resolve_symbol  # noqa: E402
from smcbot.timeutil import BrokerClock  # noqa: E402

UTC = timezone.utc


def main() -> None:
    import MetaTrader5 as mt5

    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["XAUUSD", "EURUSD", "GBPUSD"])
    ap.add_argument("--start", type=date.fromisoformat, default=date(2019, 1, 1))
    ap.add_argument("--end", type=date.fromisoformat, default=date.today())
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--skip-clock-check", action="store_true", help="only when the market is closed")
    args = ap.parse_args()

    clock = BrokerClock()
    connect(mt5)
    acc = mt5.account_info()
    print(f"Connected: server={acc.server if acc else '?'}")
    for name in args.symbols:
        sym = resolve_symbol(mt5, name)
        if not args.skip_clock_check:
            print(f"{sym}: broker clock UTC{check_clock(mt5, sym, clock):+g}, matches config")
        for year in range(args.start.year, args.end.year + 1):
            y0 = datetime.combine(max(args.start, date(year, 1, 1)), datetime.min.time(), tzinfo=UTC)
            y1 = datetime.combine(min(args.end + timedelta(days=1), date(year + 1, 1, 1)), datetime.min.time(), tzinfo=UTC)
            df = download_m1(mt5, sym, y0, y1, clock)
            if df.empty:
                print(f"{name} {year}: no data")
                continue
            out = args.data_dir / "m1" / name / f"{year}.parquet"
            out.parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(out)
            print(f"{name} {year}: {len(df):,} minutes, {df.index.min()} to {df.index.max()}", flush=True)
    mt5.shutdown()


if __name__ == "__main__":
    main()
