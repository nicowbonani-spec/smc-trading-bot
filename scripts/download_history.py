"""Download Dukascopy M1 bid/ask history and store it as Parquet.

Usage:
    python scripts/download_history.py --symbols XAUUSD EURUSD GBPUSD --start 2019-01-01 --end 2026-11-30

Output: data/m1/{SYMBOL}/{YEAR}.parquet  (UTC index, bid and ask OHLC, spread)
Raw day files are cached in data/raw/ so a rerun only fetches what is missing.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.data import instruments  # noqa: E402
from smcbot.data.dukascopy import Downloader, merge_bid_ask  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["XAUUSD", "EURUSD", "GBPUSD"])
    ap.add_argument("--start", type=date.fromisoformat, default=date(2019, 1, 1))
    ap.add_argument("--end", type=date.fromisoformat, default=date.today() - timedelta(days=1))
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    args = ap.parse_args()

    dl = Downloader(args.data_dir / "raw")
    for sym in args.symbols:
        inst = instruments.get(sym)
        for year in range(args.start.year, args.end.year + 1):
            y0 = max(args.start, date(year, 1, 1))
            y1 = min(args.end, date(year, 12, 31))
            out = args.data_dir / "m1" / inst.symbol / f"{year}.parquet"
            print(f"{inst.symbol} {year}: downloading {y0} to {y1}", flush=True)
            bid = dl.range(inst, y0, y1, "BID")
            ask = dl.range(inst, y0, y1, "ASK")
            m1 = merge_bid_ask(bid, ask)
            out.parent.mkdir(parents=True, exist_ok=True)
            m1.to_parquet(out)
            print(f"{inst.symbol} {year}: {len(m1):,} minutes saved to {out}", flush=True)


if __name__ == "__main__":
    main()
