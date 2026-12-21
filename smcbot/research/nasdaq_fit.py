"""Nasdaq two-part strategy, fitted on 2019-2023 on purpose (21 Dec 2026).

NOT EVIDENCE OF AN EDGE. Nico asked for a rule set built around the 2019-2023
data. About 12,000 rule variants on 12 markets were compared and this one was
picked because it looked good there. Frozen, it lost money on 2011-2018.
2024-2026 was not looked at.

All decisions use the New York cash session (09:30-16:00) of NSXUSD.

A "breakout day": every 30 minutes from 10:00, buy (sell) if the price is
  further above (below) the day's open and the previous close than 0.75x the
  average move from the open at that time of day over 14 days. Longs only if the
  previous close is above its 20-day average, shorts only if below. Stop 0.25x
  daily ATR(14), exit at the end of the session. Risk 0.3% of the start balance.
B "buy the dip": at 16:00 buy if the close is in the lowest 20% of the day's
  range and above the 50-day average. Exit at 16:00 on the first day that closes
  in the top 20% of its range. Stop 2x ATR(20). Risk 1.5%.

Costs: 2 points spread plus 1 point slippage on every entry, stop and time
exit, and the 2026 FTMO long swap (0.026% of the position per night).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..timeutil import NEW_YORK

SPREAD = 2.0
SWAP_LONG = 2.6e-4
MINUTES = 390
LAST_MINUTE = 388
MAX_HOLE_DAYS = 7
RISK_A, RISK_B = 0.3, 1.5   # % of the start balance per trade


@dataclass
class Trade:
    part: str
    side: int
    entry_i: int      # position in the M1 frame
    exit_i: int
    entry: float
    stop_dist: float
    r: float          # result after costs, in R


class Market:
    """M1 bid bars plus the session matrices used for the signals.

    HistData lacks most sessions from 17 Feb to 30 Jul 2023. `block` numbers the
    stretches between holes of more than a week: averages restart in each stretch
    and no trade is held across a hole.
    """

    def __init__(self, m1: pd.DataFrame):
        ny = m1.index.tz_convert(NEW_YORK).tz_localize(None)
        self.times = ny
        self.o, self.h, self.l, self.c = (m1[f"{x}_bid"].to_numpy() for x in ("open", "high", "low", "close"))
        minute = np.asarray(ny.hour * 60 + ny.minute) - 570
        inside = (minute >= 0) & (minute < MINUTES) & np.asarray(ny.dayofweek < 5)
        close = pd.DataFrame({"d": ny.normalize()[inside], "m": minute[inside], "c": self.c[inside]})
        close = close.pivot(index="d", columns="m", values="c").reindex(columns=range(MINUTES))
        has = close.notna().to_numpy()
        # skip days whose session data is missing at the start or the end
        good = has[:, :5].any(1) & has[:, -10:].any(1) & (has.mean(1) > 0.6)
        close = close[good].ffill(axis=1).bfill(axis=1)
        g = pd.DataFrame({"o": self.o[inside], "h": self.h[inside], "l": self.l[inside]}).groupby(ny.normalize()[inside])
        d = g.agg(o=("o", "first"), h=("h", "max"), l=("l", "min")).loc[close.index]
        d["c"] = close.iloc[:, -1]
        d["block"] = (d.index.to_series().diff() > pd.Timedelta(days=MAX_HOLE_DAYS)).cumsum()
        prev = d["c"].groupby(d["block"]).shift()
        d["prev"] = prev
        d["tr"] = np.maximum(d["h"], prev) - np.minimum(d["l"], prev)
        self.daily, self.close = d, close.to_numpy()

    def rolling(self, x: pd.Series | pd.DataFrame, days: int, lag: int = 0) -> pd.Series | pd.DataFrame:
        """Average of the last `days` sessions, `lag` sessions ago, inside each stretch."""
        parts = [x[self.daily["block"] == b].rolling(days).mean().shift(lag) for b in self.daily["block"].unique()]
        return pd.concat(parts)

    def index_at(self, wall) -> int:
        return min(int(np.searchsorted(self.times.values, np.datetime64(wall))), len(self.c) - 1)


def run_trade(mk: Market, part: str, side: int, i: int, last: int, stop_dist: float,
              cost_mult: float = 1.0) -> Trade:
    """Market entry at the open of bar i, exit at the stop or the close of bar `last`."""
    spread = SPREAD * cost_mult
    slip = spread / 2
    entry = mk.o[i] + spread + slip if side > 0 else mk.o[i] - slip
    stop = entry - side * stop_dist
    window = slice(i, last + 1)
    hit = mk.l[window] <= stop if side > 0 else mk.h[window] + spread >= stop
    if hit.any():
        j = i + int(hit.argmax())
        exit_ = min(stop, mk.o[j]) - slip if side > 0 else max(stop, mk.o[j] + spread) + slip
    else:
        j = last
        exit_ = mk.c[j] - slip if side > 0 else mk.c[j] + spread + slip
    return Trade(part, side, i, j, entry, stop_dist, side * (exit_ - entry) / stop_dist)


def breakout_days(mk: Market, cost_mult: float = 1.0) -> list[Trade]:
    d = mk.daily
    prev = d["prev"].to_numpy()
    atr = mk.rolling(d["tr"], 14, 1).to_numpy()
    mean20 = mk.rolling(d["c"], 20, 1).to_numpy()
    opens = d["o"].to_numpy()
    usual = mk.rolling(pd.DataFrame(np.abs(mk.close / opens[:, None] - 1), index=d.index), 14, 1).to_numpy()
    trades = []
    for k, day in enumerate(d.index):
        if np.isnan([atr[k], mean20[k], usual[k, 0]]).any():
            continue
        side = 1 if prev[k] > mean20[k] else -1
        base = max(opens[k], prev[k]) if side > 0 else min(opens[k], prev[k])
        start = mk.index_at(day + pd.Timedelta(hours=9, minutes=30))
        last = mk.index_at(day + pd.Timedelta(hours=9, minutes=30 + LAST_MINUTE))
        free_from = start
        for m in range(29, LAST_MINUTE - 30, 30):          # last closed minute before 10:00, 10:30, ...
            level = base * (1 + side * 0.75 * usual[k, m])
            i = mk.index_at(day + pd.Timedelta(hours=9, minutes=30 + m + 1))
            if i <= free_from or (mk.close[k, m] - level) * side <= 0:
                continue
            t = run_trade(mk, "A", side, i, last, 0.25 * atr[k], cost_mult)
            trades.append(t)
            free_from = t.exit_i
    return trades


def buy_the_dip(mk: Market, cost_mult: float = 1.0) -> list[Trade]:
    d = mk.daily
    place = ((d["c"] - d["l"]) / (d["h"] - d["l"])).to_numpy()
    atr = mk.rolling(d["tr"], 20).to_numpy()
    up = (d["c"] > mk.rolling(d["c"], 50)).to_numpy()
    block = d["block"].to_numpy()
    at_close = [mk.index_at(x + pd.Timedelta(hours=16)) for x in d.index]
    strong = np.flatnonzero(place > 0.8)
    trades, free_from = [], -1
    for k in np.flatnonzero((place < 0.2) & up & ~np.isnan(atr)):
        later = strong[(strong > k) & (block[strong] == block[k])]
        if at_close[k] <= free_from or not len(later):
            continue
        t = run_trade(mk, "B", 1, at_close[k], at_close[later[0]] - 1, 2 * atr[k], cost_mult)
        roll = pd.Timedelta(hours=7)                       # the swap day ends at 17:00 New York
        nights = ((mk.times[t.exit_i] + roll).normalize() - (mk.times[t.entry_i] + roll).normalize()).days
        t.r -= nights * SWAP_LONG * cost_mult * t.entry / t.stop_dist
        trades.append(t)
        free_from = t.exit_i
    return trades


def ftmo_days(mk: Market, trades: list[Trade], risk_pct: float | None = None) -> pd.DataFrame:
    """Per FTMO day (midnight Prague = 18:00 New York): closed result and lowest
    equity against the balance at the start of the day, in % of the start balance."""
    floating, closed = np.zeros(len(mk.c)), np.zeros(len(mk.c))
    for t in trades:
        risk = risk_pct or (RISK_A if t.part == "A" else RISK_B)
        w = slice(t.entry_i, t.exit_i)
        worst = mk.l[w] - t.entry if t.side > 0 else t.entry - mk.h[w] - SPREAD
        floating[w] += worst / t.stop_dist * risk
        closed[t.exit_i] += t.r * risk
    day = (mk.times + pd.Timedelta(hours=6)).normalize()
    df = pd.DataFrame({"closed": closed, "floating": floating})
    running = df.groupby(day)["closed"].cumsum()
    low = (running + df["floating"]).groupby(day).min().clip(upper=0)
    return pd.DataFrame({"pnl": df.groupby(day)["closed"].sum(), "low": low})


def challenge(days: pd.DataFrame) -> tuple[str, int]:
    """One FTMO 1-Step attempt: +10%, 3% daily loss, 10% trailing from the highest
    end-of-day balance, best day at most half of all winning days."""
    balance = peak = wins = best = 0.0
    for n, (pnl, low) in enumerate(zip(days["pnl"], days["low"])):
        if low <= -3:
            return "daily loss", n
        if balance + low <= peak - 10:
            return "max loss", n
        balance += pnl
        peak = max(peak, balance)
        if pnl > 0:
            wins += pnl
            best = max(best, pnl)
        if balance >= 10 and best <= wins / 2:
            return "passed", n
    return "open", len(days)
