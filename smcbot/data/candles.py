"""Resample M1 bid/ask candles to higher timeframes.

Candles are labelled by their OPEN time (UTC), like MT5. A candle is only
complete once the next candle has started; the strategy must never see an
incomplete candle.

H4 and D1 candles are aligned to the broker day, which starts at 17:00
New York time (= 00:00 server time on "New York + 7" brokers). Aligning
them to UTC midnight instead would give different candles from MT5.
"""
from __future__ import annotations

import pandas as pd

from ..timeutil import NEW_YORK

INTRADAY = {"M1": "1min", "M5": "5min", "M15": "15min", "H1": "1h"}
BROKER_ALIGNED = {"H4": "4h", "D1": "1D"}


def _agg_spec(columns) -> dict:
    agg = {}
    for side in ("bid", "ask"):
        agg[f"open_{side}"] = "first"
        agg[f"high_{side}"] = "max"
        agg[f"low_{side}"] = "min"
        agg[f"close_{side}"] = "last"
    agg["volume_bid"] = "sum"
    agg["spread"] = "median"
    return {c: agg[c] for c in agg if c in columns}


def resample(m1: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    spec = _agg_spec(m1.columns)
    if timeframe in INTRADAY:
        out = m1.resample(INTRADAY[timeframe], label="left", closed="left").agg(spec)
        return out.dropna(subset=["open_bid"])
    if timeframe in BROKER_ALIGNED:
        # Shift into broker wall-clock time (New York + 7h), resample there,
        # then shift back to UTC.
        broker = m1.copy()
        broker.index = broker.index.tz_convert(NEW_YORK).tz_localize(None) + pd.Timedelta(hours=7)
        out = broker.resample(BROKER_ALIGNED[timeframe], label="left", closed="left").agg(spec)
        out = out.dropna(subset=["open_bid"])
        ny_wall = out.index - pd.Timedelta(hours=7)
        out.index = ny_wall.tz_localize(NEW_YORK, ambiguous="raise", nonexistent="shift_forward").tz_convert("UTC")
        out.index.name = "time"
        return out
    raise ValueError(f"unknown timeframe {timeframe}")
