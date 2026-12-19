"""Market structure: swing points (fractals) and fair value gaps.

Spec v1, "Definitions":
- Swing high (low): a candle whose high (low) is strictly higher (lower) than
  the n candles before and the n after. n = 3 on M15, 2 on M5.
- A swing is only usable from the close of the n-th candle after it. The
  helpers below therefore return the CONFIRMATION index next to the swing.
- Bullish FVG at candle i: low[i] > high[i-2]. Bearish: high[i] < low[i-2].
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def swing_flags(high: np.ndarray, low: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Boolean arrays: is candle k a swing high / swing low (needs k+n to exist)."""
    high, low = np.asarray(high, float), np.asarray(low, float)
    size = len(high)
    sh = np.zeros(size, bool)
    sl = np.zeros(size, bool)
    for k in range(n, size - n):
        h, l = high[k], low[k]
        if h > high[k - n:k].max() and h > high[k + 1:k + n + 1].max():
            sh[k] = True
        if l < low[k - n:k].min() and l < low[k + 1:k + n + 1].min():
            sl[k] = True
    return sh, sl


def last_confirmed(prices: np.ndarray, flags: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """For every index t: price and index of the latest swing confirmed by the close of t.

    A swing at k is confirmed at k + n. Returns (price, swing_index) arrays,
    NaN / -1 where none exists yet.
    """
    size = len(prices)
    price = np.full(size, np.nan)
    where = np.full(size, -1, dtype=np.int64)
    cur_p, cur_k = np.nan, -1
    pending = {k + n: k for k in np.flatnonzero(flags)}
    for t in range(size):
        if t in pending:
            cur_k = pending[t]
            cur_p = prices[cur_k]
        price[t], where[t] = cur_p, cur_k
    return price, where


@dataclass(frozen=True)
class FVG:
    middle: int     # index of the displacement candle (the gap sits around it)
    top: float
    bottom: float
    bullish: bool

    @property
    def size(self) -> float:
        return self.top - self.bottom

    def near_edge(self) -> float:
        """Edge that price reaches first on a retrace: top for bullish, bottom for bearish."""
        return self.top if self.bullish else self.bottom

    def midpoint(self) -> float:
        return (self.top + self.bottom) / 2


def fvg_at(high: np.ndarray, low: np.ndarray, i: int, bullish: bool) -> FVG | None:
    """FVG formed by candles i-2, i-1, i (known at the close of i)."""
    if i < 2:
        return None
    if bullish and low[i] > high[i - 2]:
        return FVG(i - 1, float(low[i]), float(high[i - 2]), True)
    if not bullish and high[i] < low[i - 2]:
        return FVG(i - 1, float(low[i - 2]), float(high[i]), False)
    return None
