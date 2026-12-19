"""Simulate one limit order and the trade that follows, on M1 bid/ask bars.

Pessimistic rules (spec v1):
- A limit order fills only if price trades THROUGH it by one tick. Buys fill
  on the ask, sells on the bid.
- If stop and target are both possible inside one bar, the stop wins.
- On the fill bar itself only the stop is checked, never a target.
- Stops fill at the stop or worse (gaps), plus slippage.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..sessions import time_exit_utc
from ..timeutil import NEW_YORK
from .costs import Costs

MIN = pd.Timedelta(minutes=1).value
M5 = pd.Timedelta(minutes=5).value


class Bars:
    """M1 arrays for fast simulation."""

    def __init__(self, m1: pd.DataFrame):
        self.t = m1.index.as_unit("ns").asi8
        for k in ("open", "high", "low", "close"):
            setattr(self, k[0] + "b", m1[f"{k}_bid"].to_numpy(float))
            setattr(self, k[0] + "a", m1[f"{k}_ask"].to_numpy(float))

    def idx(self, ts) -> int:
        return int(np.searchsorted(self.t, pd.Timestamp(ts).value, side="left"))


@dataclass
class Result:
    status: str                 # filled | expired | cancelled_extreme | cancelled_news | no_data
    fill_time: pd.Timestamp | None = None
    exit_time: pd.Timestamp | None = None
    exit_reason: str | None = None   # stop | breakeven | tp1_then_stop | tp2 | target | time_exit | end_of_data
    r_gross: float = 0.0        # includes slippage, before commission
    r: float = 0.0              # after commission
    tp1_hit: bool = False


def simulate(bars: Bars, side: int, entry: float, sl: float, tp1: float | None, tp2: float | None,
             order_time: pd.Timestamp, expiry: pd.Timestamp, extreme: float, costs: Costs,
             exit_style: str = "A", fixed_rr: float = 2.0, news_windows: list[tuple[pd.Timestamp, pd.Timestamp]] = ()) -> Result:
    tick = costs.tick
    risk = abs(entry - sl)
    i = bars.idx(order_time)
    end = bars.idx(expiry)
    n = len(bars.t)
    news_starts = sorted(w[0].value for w in news_windows if w[1] > order_time)
    fill = None
    while i < min(end, n):
        t = bars.t[i]
        if news_starts and news_starts[0] <= t:
            if news_starts[0] < expiry.value:
                return Result("cancelled_news")
        if side == 1 and bars.la[i] <= entry - tick:
            fill = i
            break
        if side == -1 and bars.hb[i] >= entry + tick:
            fill = i
            break
        # M5 candle closes at the end of this minute: closed beyond the extreme?
        if (t + MIN) % M5 == 0:
            c = bars.cb[i]
            if (side == -1 and c > extreme) or (side == 1 and c < extreme):
                return Result("cancelled_extreme")
        i += 1
    if fill is None:
        return Result("expired" if i < n else "no_data")

    fill_ts = pd.Timestamp(bars.t[fill], tz="UTC")
    t_exit = pd.Timestamp(time_exit_utc(fill_ts.tz_convert(NEW_YORK).date())).value
    target = tp1 if exit_style == "A" else entry + side * fixed_rr * risk
    stop = sl
    remaining, realized = 1.0, 0.0
    tp1_done = False
    reason = None
    i = fill
    while i < n:
        t = bars.t[i]
        if t >= t_exit:
            px = (bars.ob[i] - costs.slippage) if side == 1 else (bars.oa[i] + costs.slippage)
            reason = "time_exit"
            break
        # stop first
        if side == 1 and bars.lb[i] <= stop:
            px = (min(stop, bars.ob[i]) if i > fill else stop) - costs.slippage
            reason = "breakeven" if tp1_done else "stop"
            break
        if side == -1 and bars.ha[i] >= stop:
            px = (max(stop, bars.oa[i]) if i > fill else stop) + costs.slippage
            reason = "breakeven" if tp1_done else "stop"
            break
        if i > fill and target is not None:
            hit = (side == 1 and bars.hb[i] >= target + tick) or (side == -1 and bars.la[i] <= target - tick)
            if hit:
                if exit_style == "A" and not tp1_done:
                    realized += 0.5 * side * (target - entry)
                    remaining = 0.5
                    tp1_done = True
                    stop = entry
                    target = tp2
                else:
                    px = target
                    reason = "tp2" if exit_style == "A" else "target"
                    break
        i += 1
    else:
        i = n - 1
        px = bars.cb[i] if side == 1 else bars.ca[i]
        reason = "end_of_data"
    realized += remaining * side * (px - entry)
    r_gross = realized / risk
    r = r_gross - 2 * costs.commission_per_side / risk
    return Result("filled", fill_ts, pd.Timestamp(bars.t[i], tz="UTC"), reason, r_gross, r, tp1_done)
