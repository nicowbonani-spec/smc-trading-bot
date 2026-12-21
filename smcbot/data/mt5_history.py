"""Download M1 history from a MetaTrader 5 terminal.

Runs on Windows with the MT5 terminal open and logged in. MT5 bars carry
bid prices and a per-bar spread (in points, usually the lowest spread seen
in that minute), so ask prices are rebuilt as bid + spread. The backtest
adds a realistic spread on top, so this is not the only cost model.

Bar times from MT5 are broker wall-clock time. They are converted to UTC
with the BrokerClock, after checking that the clock matches the live
broker offset.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from ..timeutil import BrokerClock, broker_epoch_to_utc, detect_offset_hours

UTC = timezone.utc


def connect(mt5) -> None:
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")


def resolve_symbol(mt5, name: str) -> str:
    """Find the broker's name for a symbol (e.g. XAUUSD, XAUUSD.a, XAUUSDm)."""
    if mt5.symbol_info(name) is not None:
        mt5.symbol_select(name, True)
        return name
    matches = [s.name for s in (mt5.symbols_get(f"*{name}*") or [])]
    if not matches:
        raise KeyError(f"{name} not found in this MT5 terminal")
    best = sorted(matches, key=len)[0]
    mt5.symbol_select(best, True)
    return best


FRESH_SECONDS = 60       # a tick further than this from a whole half hour is stale
CLOCK_HELPERS = ("EURUSD", "GBPUSD", "USDJPY")   # FX trades almost 24h: freshest ticks


def check_clock(mt5, symbol, clock: BrokerClock) -> float:
    """Compare the configured broker clock with the broker's live offset.

    The broker clock is the same for every symbol, so the freshest tick of the
    given symbol(s) and a few FX pairs is used. A tick counts only if it is at
    most FRESH_SECONDS away from a whole half hour of offset; an old tick (for
    example from an index in its nightly pause) would measure a wrong offset.
    """
    names = [symbol] if isinstance(symbol, str) else list(symbol)
    ticks = []
    for name in names + [h for h in CLOCK_HELPERS if h not in names]:
        if name not in names and mt5.symbol_info(name) is None:
            continue
        t = mt5.symbol_info_tick(name)
        if t is not None and t.time:
            ticks.append(t.time)
    now = datetime.now(UTC)
    if not ticks:
        raise RuntimeError("no fresh tick: run the clock check while the market is open")
    tick_time = max(ticks)
    measured = detect_offset_hours(tick_time, now)
    lag = abs((tick_time - now.timestamp()) - measured * 3600)
    if lag > FRESH_SECONDS or abs(measured) > 14:
        raise RuntimeError("no fresh tick: run the clock check while the market is open")
    expected = clock.offset_hours_at(now)
    if measured != expected:
        raise RuntimeError(f"broker offset is UTC{measured:+g} but the clock config says UTC{expected:+g}")
    return measured


def bars_to_frame(rates, point: float, clock: BrokerClock) -> pd.DataFrame:
    raw = pd.DataFrame(rates)
    if raw.empty:
        return raw
    idx = pd.DatetimeIndex(broker_epoch_to_utc(raw["time"].astype("int64"), clock), name="time")
    spread = raw["spread"].to_numpy() * point
    df = pd.DataFrame(index=idx)
    for col in ("open", "high", "low", "close"):
        df[f"{col}_bid"] = raw[col].to_numpy()
        df[f"{col}_ask"] = raw[col].to_numpy() + spread
    df["volume_bid"] = raw["tick_volume"].to_numpy().astype(float)
    df["spread"] = spread
    return df


def download_m1(mt5, symbol: str, start: datetime, end: datetime, clock: BrokerClock,
                chunk_days: int = 20) -> pd.DataFrame:
    """M1 bars between two UTC datetimes, fetched in chunks."""
    info = mt5.symbol_info(symbol)
    frames = []
    t = start
    while t < end:
        t2 = min(t + timedelta(days=chunk_days), end)
        # MT5 expects the range in broker wall-clock time. The Python package
        # reads a naive datetime as the PC's local time and shifts it, so the
        # wall-clock value is labelled UTC, which it passes through unchanged.
        s_srv = clock.utc_to_server(t).replace(tzinfo=UTC)
        e_srv = clock.utc_to_server(t2).replace(tzinfo=UTC)
        rates = mt5.copy_rates_range(symbol, mt5.TIMEFRAME_M1, s_srv, e_srv)
        if rates is not None and len(rates):
            frames.append(bars_to_frame(rates, info.point, clock))
        t = t2
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames)
    df = df[~df.index.duplicated(keep="first")].sort_index()
    return df[(df.index >= start) & (df.index < end)]
