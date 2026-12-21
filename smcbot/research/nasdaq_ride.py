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
together, so both periods are used up. 2024 and later were not looked at.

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


def ride(mk: Market, day_open: float, i: int, last: int, stop_dist: float, cost_mult: float = 1.0) -> Trade:
    spread = SPREAD_SHARE * day_open * cost_mult
    slip = spread / 2
    entry = mk.o[i] + spread + slip
    stop, exit_, j = entry - stop_dist, None, last
    for m in range(i, last + 1):
        if mk.l[m] <= stop:
            exit_, j = (min(stop, mk.o[m]) if m > i else stop) - slip, m
            break
        if mk.c[m] > entry + stop_dist:
            stop = entry
    if exit_ is None:
        exit_ = mk.c[last] - slip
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
            up = mk.close[k, m] > max(opens[k], prev[k]) * (1 + BAND * usual[k, m])
            down = mk.close[k, m] < min(opens[k], prev[k]) * (1 - BAND * usual[k, m])
            if up:
                start = day + pd.Timedelta(hours=9, minutes=30)
                i = mk.index_at(start + pd.Timedelta(minutes=m + 1))
                last = mk.index_at(start + pd.Timedelta(minutes=LAST_MINUTE + 1)) - 1
                if i < last:
                    trades.append(ride(mk, opens[k], i, last, STOP_ATR * atr[k], cost_mult))
            if up or down:
                break
    return trades
