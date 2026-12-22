"""Backtest of spec v4.1 (smcbot.strategy.tjr): costs, fills, random benchmark."""
from __future__ import annotations

import multiprocessing as mp
import random
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..data.calendar import is_us_holiday
from ..data.histdata import TYPICAL_SPREAD
from ..strategy.tjr import SYMBOLS, TJR_SESSION, IndexData, Session, Signal, TjrConfig, day_signals
from .costs import COSTS, Costs
from .fills import Bars, simulate

SPREAD = {"SPXUSD": 0.5, "NSXUSD": 2.0}      # index points
TICK = 0.01
MAX_GAP_NS = 5 * 60_000_000_000
NEWS_FILE = Path(__file__).resolve().parents[2] / "config" / "us_news_days.csv"


def trading_days(start: date, end: date) -> list[date]:
    """Weekdays without US holidays, CPI, jobs report or scheduled Fed decision."""
    news = set(pd.to_datetime(pd.read_csv(NEWS_FILE)["date"]).dt.date)
    days = (start + timedelta(days=i) for i in range((end - start).days + 1))
    return [d for d in days if d.weekday() < 5 and not is_us_holiday(d) and d not in news]


def with_spread(m1: pd.DataFrame, spread: float) -> pd.DataFrame:
    out = m1.copy()
    for k in ("open", "high", "low", "close"):
        out[f"{k}_ask"] = out[f"{k}_bid"] + spread
    return out


class Market:
    """Bars and costs of one index at one cost level."""

    def __init__(self, symbol: str, m1: pd.DataFrame, cost_mult: float = 1.0):
        if symbol in SPREAD:
            self.spread = SPREAD[symbol] * cost_mult
            self.costs = Costs(TICK, 0.0, 0.5 * self.spread)
        else:                                      # FX and gold: spread, commission and slippage of spec v1
            self.spread = TYPICAL_SPREAD[symbol] * cost_mult
            self.costs = COSTS[symbol].scaled(cost_mult)
        self.bars = Bars(with_spread(m1, self.spread))

    def entry_price(self, ts: pd.Timestamp, side: int) -> float | None:
        """Market order: next open, across the spread, plus slippage."""
        i = self.bars.idx(ts)
        if i >= len(self.bars.t) or self.bars.t[i] != ts.value:
            return None
        px = self.bars.oa[i] if side == 1 else self.bars.ob[i]
        return float(px + side * max(self.costs.slippage, 2 * self.costs.tick))

    def run(self, ts, side, entry, sl, tp1, tp2):
        res = simulate(self.bars, side, entry, sl, tp1, tp2, ts, ts + pd.Timedelta(minutes=1), sl, self.costs)
        if res.status != "filled":
            return None
        a, b = self.bars.idx(res.fill_time), self.bars.idx(res.exit_time)
        if b > a and np.diff(self.bars.t[a:b + 1]).max() > MAX_GAP_NS:
            return None                        # data hole during the trade
        return res


def pick_targets(levels: list[float], entry: float, side: int, risk: float, cfg: TjrConfig):
    """(first target, second target or None), or None for no trade. `levels` are in order of distance.

    Half is closed at the first target, then the stop moves to the entry. Without
    a second target the rest runs until the time exit.
    levels      first level from min_rr, then the next level (v4.1)
    early_1r    exactly 1R, then the first level from 1.5R; same trades as v4.1
    near_level  first level from 0.5R, then the next level at least 1R away
    """
    def beyond(rr: float) -> list[float]:
        return [p for p in levels if side * (p - entry) >= rr * risk]

    if cfg.exits == "near_level":
        near = beyond(0.5)
        if not near:
            return None
        return near[0], next((p for p in beyond(1.0) if p != near[0]), None)
    far = beyond(cfg.min_rr)
    if not far:
        return None
    if cfg.exits == "early_1r":
        return entry + side * risk, next(iter(beyond(1.5)), None)
    if cfg.exits != "levels":
        raise ValueError(cfg.exits)
    return far[0], (far[1] if len(far) > 1 else None)


def plan(sig: Signal, market: Market, cfg: TjrConfig):
    """Entry, stop and targets, or None if no target is far enough away."""
    ts = sig.entry_time.as_unit("ns")
    entry = market.entry_price(ts, sig.side)
    if entry is None:
        return None
    sl = sig.stop_base - sig.side * market.spread
    risk = sig.side * (entry - sl)
    if risk <= 2 * market.spread:
        return None
    picked = pick_targets([p for p in sig.targets if sig.side * (p - entry) > 0], entry, sig.side, risk, cfg)
    if picked is None:
        return None
    return ts, entry, sl, *picked, risk


def backtest(signals: list[list[Signal]], markets: dict[str, Market], cfg: TjrConfig = TjrConfig()) -> pd.DataFrame:
    """At most one trade per day: the first signal with a valid plan."""
    rows = []
    for sigs in signals:
        for s in sigs:
            p = plan(s, markets[s.symbol], cfg)
            if p is None:
                continue
            ts, entry, sl, tp1, tp2, risk = p
            res = markets[s.symbol].run(ts, s.side, entry, sl, tp1, tp2)
            if res is not None:
                rows.append(dict(symbol=s.symbol, day=s.day, year=s.day.year, side=s.side, level=s.level, entry_time=ts,
                                 entry=entry, sl=sl, tp1=tp1, tp2=tp2, risk=risk, atr=s.atr_m5,
                                 rr1=abs(tp1 - entry) / risk, rr2=abs(tp2 - entry) / risk if tp2 is not None else np.nan,
                                 exit_time=res.exit_time, exit_reason=res.exit_reason, r=res.r, r_gross=res.r_gross))
            break
    return pd.DataFrame(rows)


_DATA: dict[str, IndexData] = {}


def _one_day(job):
    day, symbols, session = job
    return day_signals(_DATA, day, symbols=symbols, session=session)


def all_signals(data: dict[str, IndexData], days: list[date], symbols: tuple[str, ...] = SYMBOLS,
                session: Session = TJR_SESSION) -> tuple[list[list[Signal]], int]:
    """Signals per day in day order. Days are independent, so they run in parallel where fork exists."""
    out, skipped = [], 0
    _DATA.clear()
    _DATA.update(data)
    jobs = [(d, symbols, session) for d in days]
    if len(days) > 50 and "fork" in mp.get_all_start_methods():
        with mp.get_context("fork").Pool() as pool:
            found = pool.map(_one_day, jobs, chunksize=10)
    else:
        found = [_one_day(j) for j in jobs]
    for s in found:
        if s is None:
            skipped += 1
        else:
            out.append(s)
    return out, skipped


def random_run(trades: pd.DataFrame, data: dict[str, IndexData], markets: dict[str, Market], days: list[date],
               seed: int, session: Session = TJR_SESSION) -> pd.Series:
    """One random trade per real trade: same index and year, random day, minute and
    direction, same stop in M5 ATR and same targets in R."""
    from ..strategy.indicators import atr as atr_fn
    rng = random.Random(seed)
    by_year: dict[int, list[date]] = {}
    for d in days:
        by_year.setdefault(d.year, []).append(d)
    e0, e1 = session.entry.bounds_utc(days[0])
    minutes = int((e1 - e0).total_seconds() // 60)
    for s in data:
        if not hasattr(data[s], "atr5_all"):
            data[s].atr5_all = atr_fn(data[s].m5.h, data[s].m5.l, data[s].m5.c)
    out = []
    for t in trades.itertuples():
        m, m5 = markets[t.symbol], data[t.symbol].m5
        for _ in range(50):
            day = rng.choice(by_year[t.year])
            ts = pd.Timestamp(session.entry.bounds_utc(day)[0]).as_unit("ns") + pd.Timedelta(minutes=rng.randrange(1, minutes + 1))
            side = rng.choice((1, -1))
            entry = m.entry_price(ts, side)
            if entry is None:
                continue
            k = int(np.searchsorted(m5.t, ts.value - data[t.symbol].b, side="right")) - 1
            risk = t.risk / t.atr * data[t.symbol].atr5_all[k]
            tp2 = None if np.isnan(t.rr2) else entry + side * t.rr2 * risk
            res = m.run(ts, side, entry, entry - side * risk, entry + side * t.rr1 * risk, tp2)
            if res is not None:
                out.append(res.r)
                break
    return pd.Series(out, dtype=float)


def max_drawdown_pct(r: pd.Series, risk_pct: float = 0.5) -> float:
    eq = np.concatenate([[1.0], np.cumprod(1 + r.to_numpy() * risk_pct / 100)])
    return float(((np.maximum.accumulate(eq) - eq) / np.maximum.accumulate(eq)).max() * 100)
