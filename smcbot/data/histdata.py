"""Import HistData.com "Generic ASCII" M1 files.

Line format:  20190102 170000;1.146100;1.146200;1.146000;1.146100;0
              date time;open;high;low;close;volume

Bars are labelled by their open time. Prices are bid prices. There is no
spread, so ask prices are built from a fixed, assumed spread per instrument
(see TYPICAL_SPREAD), and the backtest adds its own cost model on top.

Time stamps: HistData documents "EST without daylight saving" (fixed UTC-5),
but the data says otherwise. EURUSD jobs-report (08:30 New York) check on
2019-2026 data, done 18 Dec 2026:
    fixed UTC-5:                          22/91 days at 08:30 (24%)
    New York time with US DST dates:      59/90 (66%), misses at 07:30 in early Nov
    UTC-5, +1h on EU summer-time dates:   63/90 (70%), remaining misses are
                                          moved releases or holidays
So stamps are UTC-5 in winter and UTC-4 while Europe is on summer time.
Set TIMESTAMPS_EU_DST = False to go back to fixed EST.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

# Assumed typical raw-account spreads (price units), used only to fill the
# ask side. Conservative rather than optimistic.
TYPICAL_SPREAD = {"EURUSD": 0.00010, "GBPUSD": 0.00015, "XAUUSD": 0.25,
                  "USDJPY": 0.012, "AUDUSD": 0.00012, "USDCAD": 0.00018, "USDCHF": 0.00016,
                  # trend-system markets (index / commodity CFDs, conservative)
                  "XAGUSD": 0.03, "WTIUSD": 0.04, "SPXUSD": 0.5, "NSXUSD": 2.0, "GRXEUR": 1.5,
                  "UKXGBP": 1.5, "JPXJPY": 10.0, "AUXAUD": 1.5}
EST_FIXED_OFFSET = pd.Timedelta(hours=5)  # UTC = EST + 5h
TIMESTAMPS_EU_DST = True
LONDON = ZoneInfo("Europe/London")


def stamps_to_utc(wall: pd.Series) -> pd.DatetimeIndex:
    utc0 = (wall + EST_FIXED_OFFSET).dt.tz_localize("UTC")
    if TIMESTAMPS_EU_DST:
        # The EU switch happens Sunday 01:00 UTC, when FX and gold are closed.
        london_wall = utc0.dt.tz_convert(LONDON).dt.tz_localize(None)
        summer = (london_wall - utc0.dt.tz_localize(None)) != pd.Timedelta(0)
        utc0 = utc0 - pd.to_timedelta(summer.astype(int), unit="h")
    return pd.DatetimeIndex(utc0, name="time")


def parse(text: str | io.TextIOBase, symbol: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text) if isinstance(text, str) else text, sep=";", header=None,
                     names=["ts", "open", "high", "low", "close", "volume"], dtype={"ts": str})
    if df.empty:
        return df
    idx = stamps_to_utc(pd.to_datetime(df["ts"], format="%Y%m%d %H%M%S"))
    spread = TYPICAL_SPREAD[symbol.upper()]
    out = pd.DataFrame(index=idx)
    for col in ("open", "high", "low", "close"):
        out[f"{col}_bid"] = df[col].to_numpy(dtype=float)
        out[f"{col}_ask"] = df[col].to_numpy(dtype=float) + spread
    out["volume_bid"] = df["volume"].to_numpy(dtype=float)
    out["spread"] = spread
    out = out[~out.index.duplicated(keep="first")].sort_index()
    return out


def read_zip(path: Path, symbol: str) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise ValueError(f"no CSV inside {path}")
        with z.open(names[0]) as f:
            return parse(io.TextIOWrapper(f, encoding="utf-8"), symbol)
