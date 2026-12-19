"""Build hand-made candles for strategy tests."""
from __future__ import annotations

import numpy as np
import pandas as pd

SPREAD = 0.0001


def frame(rows, start, freq="15min", spread=SPREAD) -> pd.DataFrame:
    """rows: list of (open, high, low, close) bid prices."""
    idx = pd.date_range(start, periods=len(rows), freq=freq, tz="UTC", name="time")
    a = np.array(rows, dtype=float)
    df = pd.DataFrame(index=idx)
    for k, col in enumerate(("open", "high", "low", "close")):
        df[f"{col}_bid"] = a[:, k]
        df[f"{col}_ask"] = a[:, k] + spread
    df["volume_bid"] = 1.0
    df["spread"] = spread
    return df


def flat(n, price=1.1000, half_range=0.0003):
    return [(price, price + half_range, price - half_range, price)] * n


def london_short_scenario():
    """EURUSD, Monday 4 + Tuesday 5 March 2024 (London = UTC in March).

    Monday has one deep candle (low 1.0950) so the previous-day low is a target.
    Tuesday 00:00-06:00 is the Asian range (high 1.1003, low 1.0997).
    07:45 sweeps the Asian / previous-day high and closes back below,
    08:00 is a bearish displacement through the 06:45 swing low,
    08:15 completes the FVG. The sell limit goes in at 08:30.
    """
    start = pd.Timestamp("2024-03-03 22:00", tz="UTC")   # broker Monday opens
    rows = flat(4 * 8)                                   # Sun 22:00 -> Mon 06:00
    rows += flat(16)                                     # Mon 06:00 -> 10:00
    rows += [(1.1000, 1.1003, 1.0950, 1.0998)]           # Mon 10:00 deep wick
    rows += flat(4 * 20 - 1)                             # -> Tue 06:00
    pre = [(1.1000, 1.1002, 1.0999, 1.1000)] * 3
    pre += [(1.1000, 1.1001, 1.0998, 1.0999)]           # 06:45 swing low 1.0998
    pre += [(1.0999, 1.1002, 1.0999, 1.1001),           # 07:00
            (1.1001, 1.1002, 1.1000, 1.1001),           # 07:15
            (1.1001, 1.1002, 1.1000, 1.1002),           # 07:30 (confirms the swing)
            (1.1002, 1.1006, 1.1001, 1.1001),           # 07:45 sweep of 1.1003
            (1.1001, 1.1001, 1.0985, 1.0986),           # 08:00 displacement + BOS
            (1.0986, 1.0990, 1.0980, 1.0982)]           # 08:15 -> FVG 1.0990-1.1001
    rows += pre
    rows += [(1.0982, 1.0984, 1.0978, 1.0980)] * 40      # quiet afterwards
    return frame(rows, start)


def m1_from(m15: pd.DataFrame, spread=SPREAD) -> pd.DataFrame:
    """Expand M15 candles into M1 bars: open -> high -> low -> close for down
    candles, open -> low -> high -> close for up candles."""
    rows = []
    for o, h, l, c in m15[["open_bid", "high_bid", "low_bid", "close_bid"]].to_numpy():
        a, b = (h, l) if c < o else (l, h)
        path = np.concatenate([np.linspace(o, a, 5, endpoint=False), np.linspace(a, b, 5, endpoint=False),
                               np.linspace(b, c, 5)])
        for k in range(15):
            p0 = path[k]
            p1 = path[k + 1] if k < 14 else c
            rows.append((p0, max(p0, p1), min(p0, p1), p1))
    return frame(rows, m15.index[0], "1min", spread)
