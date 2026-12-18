"""Download HistData.com free Generic ASCII M1 zips into data/histdata/{SYMBOL}/.

Uses the site's normal free download page: fetches the page, then posts its own
hidden form (tk, date, datemonth, platform, timeframe, fxpair) to /get.php.
Past years come as one zip per year, the current year as one zip per month.
Resumable: existing zips are skipped. One request at a time, polite delay.

    python scripts/fetch_histdata.py --symbols EURUSD GBPUSD XAUUSD --start-year 2019 --end-year 2026
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import date
from pathlib import Path

import requests

BASE = "https://www.histdata.com"
PAGE = BASE + "/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/{pair}/{year}{month}"
FORM_RE = re.compile(r'<form[^>]*id="file_down".*?</form>', re.S | re.I)
INPUT_RE = re.compile(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', re.I)


def fetch(s: requests.Session, sym: str, year: int, month: int | None, out_dir: Path, delay: float) -> str:
    tag = f"{year}" if month is None else f"{year}{month:02d}"
    out = out_dir / f"HISTDATA_ASCII_{sym}_M1_{tag}.zip"
    if out.exists() and out.stat().st_size > 0:
        return "cached"
    url = PAGE.format(pair=sym.lower(), year=year, month="" if month is None else f"/{month}")
    page = s.get(url, timeout=60)
    page.raise_for_status()
    m = FORM_RE.search(page.text)
    if not m:
        return "no form"
    fields = dict(INPUT_RE.findall(m.group(0)))
    time.sleep(delay)
    r = s.post(BASE + "/get.php", data=fields, headers={"Referer": url}, timeout=300)
    r.raise_for_status()
    if not r.content.startswith(b"PK"):
        return f"not a zip ({r.headers.get('content-type')}, {len(r.content)} bytes)"
    out_dir.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.content)
    time.sleep(delay)
    return f"saved {len(r.content) / 1e6:.1f} MB"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["EURUSD", "GBPUSD", "XAUUSD"])
    ap.add_argument("--start-year", type=int, default=2019)
    ap.add_argument("--end-year", type=int, default=date.today().year)
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--delay", type=float, default=3.0)
    args = ap.parse_args()

    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
    this_year = date.today().year
    for sym in args.symbols:
        out_dir = args.data_dir / "histdata" / sym
        for year in range(args.start_year, args.end_year + 1):
            if year < this_year:
                res = fetch(s, sym, year, None, out_dir, args.delay)
                print(f"{sym} {year}: {res}", flush=True)
                if res != "cached" and not res.startswith("saved"):
                    # some years are only offered per month; fall back
                    for month in range(1, 13):
                        print(f"{sym} {year}-{month:02d}: {fetch(s, sym, year, month, out_dir, args.delay)}", flush=True)
            else:
                for month in range(1, 13):
                    res = fetch(s, sym, year, month, out_dir, args.delay)
                    print(f"{sym} {year}-{month:02d}: {res}", flush=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
