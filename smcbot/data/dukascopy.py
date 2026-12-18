"""Download historical M1 bid/ask candles from Dukascopy.

Dukascopy publishes one LZMA-compressed file per day, side and instrument:

    https://datafeed.dukascopy.com/datafeed/{SYMBOL}/{YYYY}/{MM0}/{DD}/{SIDE}_candles_min_1.bi5

where MM0 is the month counted from 0 (January = 00). Each record is 24
bytes, big-endian: seconds since 00:00 UTC of that day (uint32), then open,
close, low, high as integers (price * scale), then volume (float32).
All times are UTC, so no broker time conversion is needed for this source.
"""
from __future__ import annotations

import lzma
import struct
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from .instruments import Instrument

BASE_URL = "https://datafeed.dukascopy.com/datafeed"
RECORD = struct.Struct(">5if")
COLUMNS = ["open", "high", "low", "close", "volume"]


def day_url(inst: Instrument, day: date, side: str) -> str:
    side = side.upper()
    if side not in ("BID", "ASK"):
        raise ValueError("side must be BID or ASK")
    return f"{BASE_URL}/{inst.dukascopy}/{day.year:04d}/{day.month - 1:02d}/{day.day:02d}/{side}_candles_min_1.bi5"


def decode_day(raw: bytes, inst: Instrument, day: date) -> pd.DataFrame:
    """Decode one day's compressed candle file into a UTC-indexed DataFrame."""
    if not raw:
        return _empty()
    data = lzma.decompress(raw)
    if len(data) % RECORD.size:
        raise ValueError(f"corrupt file for {inst.symbol} {day}: {len(data)} bytes")
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    rows = []
    for sec, o, c, lo, hi, vol in RECORD.iter_unpack(data):
        rows.append((midnight + timedelta(seconds=sec), o, hi, lo, c, vol))
    df = pd.DataFrame(rows, columns=["time", *COLUMNS]).set_index("time")
    df[["open", "high", "low", "close"]] = df[["open", "high", "low", "close"]] / inst.price_scale
    # Dukascopy fills closed-market minutes with flat zero-volume candles.
    return df[df["volume"] > 0]


def encode_day(df: pd.DataFrame, inst: Instrument, day: date) -> bytes:
    """Inverse of decode_day. Used by the tests to build sample files."""
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    out = bytearray()
    for ts, r in df.iterrows():
        out += RECORD.pack(int((ts - midnight).total_seconds()),
                           *(round(r[c] * inst.price_scale) for c in ("open", "close", "low", "high")),
                           float(r["volume"]))
    return lzma.compress(bytes(out), format=lzma.FORMAT_ALONE)


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=COLUMNS, index=pd.DatetimeIndex([], tz="UTC", name="time"), dtype=float)


class Downloader:
    """Downloads day files with a local cache, retries and a polite delay."""

    def __init__(self, cache_dir: Path, session=None, delay_s: float = 0.2, retries: int = 4):
        import requests

        self.cache_dir = Path(cache_dir)
        self.session = session or requests.Session()
        self.delay_s = delay_s
        self.retries = retries

    def _cache_path(self, inst: Instrument, day: date, side: str) -> Path:
        return self.cache_dir / inst.symbol / side.upper() / f"{day:%Y}" / f"{day:%Y-%m-%d}.bi5"

    def fetch_raw(self, inst: Instrument, day: date, side: str) -> bytes:
        path = self._cache_path(inst, day, side)
        if path.exists():
            return path.read_bytes()
        url = day_url(inst, day, side)
        for attempt in range(self.retries):
            try:
                resp = self.session.get(url, timeout=30)
                if resp.status_code == 404:
                    raw = b""
                    break
                resp.raise_for_status()
                raw = resp.content
                break
            except Exception:
                if attempt == self.retries - 1:
                    raise
                time.sleep(2 ** attempt)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        time.sleep(self.delay_s)
        return raw

    def day(self, inst: Instrument, day: date, side: str) -> pd.DataFrame:
        return decode_day(self.fetch_raw(inst, day, side), inst, day)

    def range(self, inst: Instrument, start: date, end: date, side: str) -> pd.DataFrame:
        frames = []
        d = start
        while d <= end:
            if d.weekday() != 5:  # Saturdays never trade
                df = self.day(inst, d, side)
                if len(df):
                    frames.append(df)
            d += timedelta(days=1)
        return pd.concat(frames).sort_index() if frames else _empty()


def merge_bid_ask(bid: pd.DataFrame, ask: pd.DataFrame) -> pd.DataFrame:
    """One M1 frame with bid OHLC, ask OHLC and the spread at the close."""
    df = bid.join(ask, how="inner", lsuffix="_bid", rsuffix="_ask")
    df["spread"] = df["close_ask"] - df["close_bid"]
    return df
