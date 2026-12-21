"""Download the spec v3 markets from Yahoo Finance (daily) into data/daily/.

    pip install yfinance
    python scripts/download_yahoo.py

Nico chose Yahoo on 21 Dec 2026 after Stooq's daily hit limit blocked the manual
downloads. Files are written in the Stooq format (<symbol>_d.csv with Date, Open,
High, Low, Close) plus source.csv, so the data check and tests read them unchanged:
    python scripts/run_v3.py check-data --stooq-dir data/daily

Yahoo has cash indices (^GSPC etc.) but no clean spot gold/silver, so metals,
energy, grains and bonds come from continuous futures (=F, not roll-adjusted;
the roll-gap fix in trend_v3 handles them). Data is never committed (data/ is
gitignored).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.research.trend_v3 import MARKETS  # noqa: E402

# symbol -> (Yahoo tickers to try in order, series kind)
YAHOO = {
    "es.f": (["^GSPC"], "cash"),
    "nq.c": (["^NDX"], "cash"),
    "^dax": (["^GDAXI"], "cash"),
    "fx.c": (["^STOXX50E"], "cash"),
    "x.f": (["^FTSE"], "cash"),
    "^nkx": (["^N225"], "cash"),
    "zn.f": (["ZN=F"], "future"),
    "gg.f": (["FGBL=F", "GBL=F"], "future"),
    "xauusd": (["GC=F"], "future"),
    "xagusd": (["SI=F"], "future"),
    "cl.f": (["CL=F"], "future"),
    "cb.f": (["BZ=F"], "future"),
    "ng.f": (["NG=F"], "future"),
    "hg.f": (["HG=F"], "future"),
    "zw.f": (["ZW=F"], "future"),
    "zc.f": (["ZC=F"], "future"),
    "kc.f": (["KC=F"], "future"),
    "eurusd": (["EURUSD=X"], "cash"),
    "gbpusd": (["GBPUSD=X"], "cash"),
    "usdjpy": (["JPY=X"], "cash"),
    "audusd": (["AUDUSD=X"], "cash"),
    "usdcad": (["CAD=X"], "cash"),
    "usdchf": (["CHF=X"], "cash"),
    "eurjpy": (["EURJPY=X"], "cash"),
    "nzdusd": (["NZDUSD=X"], "cash"),
}


def fetch(yf, ticker: str) -> pd.DataFrame:
    df = yf.download(ticker, start="1990-01-01", interval="1d", auto_adjust=False,
                     progress=False, threads=False)
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df[["Open", "High", "Low", "Close"]].dropna()
    df = df[(df > 0).all(axis=1)]
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df.index.name = "Date"
    return df


def main() -> None:
    import yfinance as yf

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("data/daily"))
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows, missing = [], []
    for m in MARKETS:
        tickers, kind = YAHOO[m.symbol]
        got = None
        for t in tickers:
            df = fetch(yf, t)
            if not df.empty:
                got = (t, df)
                break
            time.sleep(1)
        if got is None:
            missing.append(f"{m.name} ({'/'.join(tickers)})")
            print(f"{m.name:7s} {'/'.join(tickers)}: keine Daten")
            continue
        t, df = got
        df.to_csv(args.out / f"{m.symbol.replace('.', '_')}_d.csv", float_format="%.6f")
        rows.append({"symbol": m.symbol, "ticker": t, "kind": kind})
        print(f"{m.name:7s} {t:10s} {len(df):6d} Tage ab {df.index.min().date()}", flush=True)
        time.sleep(1)
    pd.DataFrame(rows).to_csv(args.out / "source.csv", index=False)
    print(f"\n{len(rows)} von {len(MARKETS)} Märkten in {args.out}")
    if missing:
        print("Fehlt: " + ", ".join(missing))


if __name__ == "__main__":
    main()
