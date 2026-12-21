"""Ride big Nasdaq up days to the close (21 Dec 2026).

Rules, one trade per day at most, New York time:
- From 10:00 to 15:00, every 15 minutes: breakout if the price is further from
  the day's open and the previous close than 1.5x the average move from the open
  at that time of day over 14 days.
- Only the first breakout of the day counts. Up: buy. Down: no trade that day.
- Stop 0.25x daily ATR(14). Once a minute closes 1R in profit, stop to entry.
- No target. Exit at the end of the session (15:59).
- Risk 0.75% of the start balance.

Found by comparing about 11,000 variants per index on 2019-2023 and 2011-2018
together. The final test on 2024-2026 FAILED (PF 1.11, see README).

Costs are a share of the price, so that old years with a low index are not
charged too much: spread 2 points at 11,500, plus half of it as slippage on
entry, stop and time exit. No position is held overnight, so there is no swap.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .nasdaq_fit import LAST_MINUTE, Market, Trade

SPREAD_SHARE = 2 / 11_500
BAND, STEP, STOP_ATR = 1.5, 15, 0.25
FIRST_CHECK, LAST_CHECK = 30, 330      # minutes after 09:30
RISK = 0.75


def breakout(price: float, day_open: float, prev_close: float, usual_move: float) -> int:
    """+1 / -1 if the price is unusually far above / below open and previous close, else 0."""
    if price > max(day_open, prev_close) * (1 + BAND * usual_move):
        return 1
    if price < min(day_open, prev_close) * (1 - BAND * usual_move):
        return -1
    return 0


def follow_stop(o, l, c, i: int, last: int, entry: float, stop_dist: float, slip: float) -> tuple[float, int, str] | None:
    """Long from bar i. (exit price, bar, reason) if the stop is hit up to bar `last`, else None."""
    stop, reason = entry - stop_dist, "stop"
    for m in range(i, last + 1):
        if l[m] <= stop:
            return (min(stop, o[m]) if m > i else stop) - slip, m, reason
        if c[m] > entry + stop_dist:
            stop, reason = entry, "breakeven"
    return None


def ride(mk: Market, day_open: float, i: int, last: int, stop_dist: float, cost_mult: float = 1.0) -> Trade:
    spread = SPREAD_SHARE * day_open * cost_mult
    slip = spread / 2
    entry = mk.o[i] + spread + slip
    hit = follow_stop(mk.o, mk.l, mk.c, i, last, entry, stop_dist, slip)
    exit_, j = hit[:2] if hit else (mk.c[last] - slip, last)
    return Trade("ride", 1, i, j, entry, stop_dist, (exit_ - entry) / stop_dist)


def ride_to_close(mk: Market, cost_mult: float = 1.0) -> list[Trade]:
    d = mk.daily
    opens, prev = d["o"].to_numpy(), d["prev"].to_numpy()
    atr = mk.rolling(d["tr"], 14, 1).to_numpy()
    usual = mk.rolling(pd.DataFrame(np.abs(mk.close / opens[:, None] - 1), index=d.index), 14, 1).to_numpy()
    trades = []
    for k, day in enumerate(d.index):
        if np.isnan([atr[k], prev[k], usual[k, 0]]).any():
            continue
        for m in range(FIRST_CHECK - 1, LAST_CHECK, STEP):    # last closed minute
            side = breakout(mk.close[k, m], opens[k], prev[k], usual[k, m])
            if side > 0:
                start = day + pd.Timedelta(hours=9, minutes=30)
                i = mk.index_at(start + pd.Timedelta(minutes=m + 1))
                last = mk.index_at(start + pd.Timedelta(minutes=LAST_MINUTE + 1)) - 1
                if i < last:
                    trades.append(ride(mk, opens[k], i, last, STOP_ATR * atr[k], cost_mult))
            if side:
                break
    return trades
