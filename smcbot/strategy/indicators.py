"""Indicators used by the strategy. Every value at index i uses candles 0..i only."""
from __future__ import annotations

import numpy as np
import pandas as pd


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder ATR. NaN until n candles exist."""
    high, low, close = (np.asarray(a, dtype=float) for a in (high, low, close))
    prev = np.concatenate([[np.nan], close[:-1]])
    tr = np.nanmax(np.vstack([high - low, np.abs(high - prev), np.abs(low - prev)]), axis=0)
    out = np.full(len(tr), np.nan)
    if len(tr) < n:
        return out
    out[n - 1] = tr[:n].mean()
    for i in range(n, len(tr)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def ema(values: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(np.asarray(values, dtype=float)).ewm(span=n, adjust=False).mean().to_numpy()
