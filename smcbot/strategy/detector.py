"""Find setups: sweep -> BOS with displacement -> FVG -> limit order.

Works on closed M15 bid candles labelled by open time (UTC). Every decision
made "at" candle t uses candles 0..t only; tests check this by cutting the
data off and getting the same setups.

Choices where spec v1 left room (all listed in the README):
- Sweep: the breach candle or the next one must close back on the other
  side (2 candles in total). Depth is measured from the level to the
  furthest wick over those candles, against ATR at the breach candle.
- A level is used once: the first time price trades beyond it, it is spent,
  whether that was a sweep or a breakout. Levels already traded through
  before the session starts are spent too.
- Between sweep and BOS the sweep extreme follows new extremes. A close
  beyond the extreme cancels the setup.
- BOS: the first candle within 8 candles after the sweep that closes beyond
  the latest confirmed opposite M15 swing, has a body > 1x ATR and is the
  middle candle of an FVG (or the last candle of one) of at least 0.1x ATR.
  The decision is made at the close of the candle after the BOS candle,
  because only then is the FVG around the BOS candle known.
- First target: the nearest opposite liquidity at least 1.5R away. Pool =
  Asian / London range and previous day highs and lows, plus M15 swings of
  the last day that price has not traded through. No such level: skip.
  Second target: the next pool level beyond the first; none means the
  runner rides to breakeven or the time exit.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from ..data.candles import resample
from ..sessions import ASIAN_RANGE, DAY_ENTRY, LONDON_ENTRY, LONDON_RANGE, NY_ENTRY, Window
from ..timeutil import NEW_YORK
from .config import BASELINE, StrategyConfig
from .indicators import atr as atr_fn
from .indicators import ema
from .structure import FVG, fvg_at, last_confirmed, swing_flags

M15 = pd.Timedelta(minutes=15)

SESSIONS = {
    "london": (LONDON_ENTRY, ASIAN_RANGE, "asian"),
    "new_york": (NY_ENTRY, LONDON_RANGE, "london"),
    "day": (DAY_ENTRY, ASIAN_RANGE, "asian"),
}
TF = {"M15": pd.Timedelta(minutes=15), "H1": pd.Timedelta(hours=1)}


@dataclass
class Level:
    name: str
    price: float
    is_high: bool
    spent: bool = False


@dataclass
class Setup:
    symbol: str
    session: str
    day: date
    side: int                    # +1 long, -1 short
    level_name: str
    level_price: float
    breach_time: pd.Timestamp    # open time of the candle that went beyond the level
    sweep_time: pd.Timestamp     # open time of the candle that closed back
    extreme: float
    bos_time: pd.Timestamp
    bos_swing: float
    zone_top: float
    zone_bottom: float
    order_time: pd.Timestamp     # when the limit order is placed (a candle close)
    expiry: pd.Timestamp
    entry: float
    sl: float
    tp1: float | None
    tp2: float | None
    atr: float
    spread: float
    skip_reason: str | None = None
    bias_value: int | None = None
    target_kind: str = "liquidity"   # liquidity | fixed_rr

    @property
    def risk(self) -> float:
        return abs(self.entry - self.sl)

    @property
    def rr1(self) -> float | None:
        return None if self.tp1 is None else abs(self.tp1 - self.entry) / self.risk

    def to_dict(self) -> dict:
        d = asdict(self)
        d["risk"], d["rr1"] = self.risk, self.rr1
        return d


class Bias:
    """Higher-timeframe bias, always from candles closed before the asked time."""

    def __init__(self, m15: pd.DataFrame, kind: str):
        self.kind = kind
        if kind == "h1_ema50":
            h1 = resample(m15, "H1")
            self.close_times = (h1.index + pd.Timedelta(hours=1)).as_unit("ns").asi8
            self.close = h1["close_bid"].to_numpy()
            self.ema = ema(self.close, 50)
        elif kind == "h4_structure":
            h4 = resample(m15, "H4")
            hi, lo = h4["high_bid"].to_numpy(), h4["low_bid"].to_numpy()
            sh, sl = swing_flags(hi, lo, 2)
            # close time of each H4 candle = next label (DST-safe enough: we
            # only need "closed before t").
            idx = h4.index
            closes = list(idx[1:]) + [idx[-1] + pd.Timedelta(hours=4)] if len(idx) else []
            self.close_times = pd.DatetimeIndex(closes).as_unit("ns").asi8 if len(idx) else np.array([], np.int64)
            self.hi, self.lo, self.sh, self.sl = hi, lo, sh, sl
        elif kind != "none":
            raise ValueError(f"unknown bias {kind}")

    def value(self, t: pd.Timestamp) -> int:
        """+1 longs allowed, -1 shorts allowed, 0 none, at time t."""
        if self.kind == "none":
            return 0
        last = int(np.searchsorted(self.close_times, t.value, side="right")) - 1
        if last < 0:
            return 0
        if self.kind == "h1_ema50":
            if last < 49:
                return 0
            return 1 if self.close[last] > self.ema[last] else -1
        # H4 structure: swings confirmed by candle `last` (k + 2 <= last)
        ks_h = [k for k in np.flatnonzero(self.sh) if k + 2 <= last][-2:]
        ks_l = [k for k in np.flatnonzero(self.sl) if k + 2 <= last][-2:]
        if len(ks_h) < 2 or len(ks_l) < 2:
            return 0
        hh = self.hi[ks_h[1]] > self.hi[ks_h[0]]
        hl = self.lo[ks_l[1]] > self.lo[ks_l[0]]
        if hh and hl:
            return 1
        if not hh and not hl:
            return -1
        return 0

    def allows(self, side: int, t: pd.Timestamp) -> tuple[bool, int]:
        if self.kind == "none":
            return True, 0
        v = self.value(t)
        return v == side, v


class Detector:
    def __init__(self, symbol: str, m15: pd.DataFrame, config: StrategyConfig = BASELINE,
                 news: list[pd.Timestamp] | None = None):
        self.symbol, self.cfg = symbol, config
        self.bar = TF[config.structure_tf]   # "m15" below is the structure frame (M15 or H1)
        self.m15 = m15
        self.t = m15.index
        self.tn = self.t.as_unit("ns").asi8
        self.o = m15["open_bid"].to_numpy(float)
        self.h = m15["high_bid"].to_numpy(float)
        self.l = m15["low_bid"].to_numpy(float)
        self.c = m15["close_bid"].to_numpy(float)
        self.spread = m15["spread"].to_numpy(float) if "spread" in m15 else np.zeros(len(m15))
        self.atr = atr_fn(self.h, self.l, self.c, config.atr_n)
        n = config.swing_n_m15
        self.sh, self.sl = swing_flags(self.h, self.l, n)
        self.last_sh, _ = last_confirmed(self.h, self.sh, n)
        self.last_sl, _ = last_confirmed(self.l, self.sl, n)
        self.d1 = resample(m15, "D1") if len(m15) else m15
        if config.target_pool == "extended" and len(m15):
            h1 = resample(m15, "H1")
            self.h1_close = (h1.index + pd.Timedelta(hours=1)).as_unit("ns").asi8
            self.h1_h = h1["high_bid"].to_numpy(float)
            self.h1_l = h1["low_bid"].to_numpy(float)
            self.h1_sh, self.h1_sl = swing_flags(self.h1_h, self.h1_l, config.h1_swing_n)
            server_day = (self.d1.index.tz_convert(NEW_YORK) + pd.Timedelta(hours=7)).date
            self.d1_week = np.array([d.isocalendar()[0] * 100 + d.isocalendar()[1] for d in server_day])
        self.bias = Bias(m15, config.bias) if len(m15) else None
        self.news = sorted(news or [])

    # -- helpers -----------------------------------------------------------
    def _idx(self, ts) -> int:
        """First candle with open time >= ts."""
        return int(np.searchsorted(self.tn, pd.Timestamp(ts).value, side="left"))

    def _close_time(self, i: int) -> pd.Timestamp:
        return self.t[i] + self.bar

    def _levels(self, day: date, session: str) -> list[Level] | None:
        entry_win, range_win, range_name = SESSIONS[session]
        start, _ = entry_win.bounds_utc(day)
        r0, r1 = range_win.bounds_utc(day)
        a, b = self._idx(r0), self._idx(r1)
        if b - a < 4:
            return None   # no range (holiday or missing data)
        levels = [Level(f"{range_name}_high", float(self.h[a:b].max()), True),
                  Level(f"{range_name}_low", float(self.l[a:b].min()), False)]
        s = self._idx(start)
        # spent before the session starts?
        for lv in levels:
            seg_h, seg_l = self.h[b:s], self.l[b:s]
            if len(seg_h) and ((lv.is_high and seg_h.max() > lv.price) or (not lv.is_high and seg_l.min() < lv.price)):
                lv.spent = True
        # previous broker day
        d1 = self.d1.index.as_unit("ns").asi8
        cur = int(np.searchsorted(d1, pd.Timestamp(start).value, side="right")) - 1
        if cur >= 1:
            prev = self.d1.iloc[cur - 1]
            day_start = self._idx(self.d1.index[cur])
            for name, price, is_high in (("prev_day_high", prev["high_bid"], True), ("prev_day_low", prev["low_bid"], False)):
                lv = Level(name, float(price), is_high)
                seg_h, seg_l = self.h[day_start:s], self.l[day_start:s]
                if len(seg_h) and ((is_high and seg_h.max() > price) or (not is_high and seg_l.min() < price)):
                    lv.spent = True
                levels.append(lv)
        return levels

    def _target_pool(self, side: int, t: int, levels: list[Level]) -> list[float]:
        """Opposite liquidity known at the close of candle t (shorts want lows, longs highs)."""
        n = self.cfg.swing_n_m15
        want_high = side == 1
        pool = [lv.price for lv in levels if lv.is_high == want_high]
        flags = self.sh if want_high else self.sl
        lo_k = max(0, t - self.cfg.target_swing_lookback)
        for k in np.flatnonzero(flags[lo_k:t - n + 1]) + lo_k:
            if k + n > t:
                continue
            after = slice(k + 1, t + 1)
            if want_high and self.h[after].max(initial=-np.inf) <= self.h[k]:
                pool.append(float(self.h[k]))
            if not want_high and self.l[after].min(initial=np.inf) >= self.l[k]:
                pool.append(float(self.l[k]))
        if self.cfg.target_pool == "extended":
            pool += self._extended_pool(want_high, t)
        return pool

    def _extended_pool(self, want_high: bool, t: int) -> list[float]:
        """H1 swings of the last days that price has not traded through, and last week's high / low."""
        now = (self.t[t] + self.bar).value
        out: list[float] = []
        last = int(np.searchsorted(self.h1_close, now, side="right")) - 1     # last closed H1 candle
        n = self.cfg.h1_swing_n
        if last >= 0:
            lo_k = max(0, last - self.cfg.h1_swing_lookback)
            flags = self.h1_sh if want_high else self.h1_sl
            for k in np.flatnonzero(flags[lo_k:last - n + 1]) + lo_k:
                after = slice(k + 1, last + 1)
                if want_high and self.h1_h[after].max(initial=-np.inf) <= self.h1_h[k]:
                    out.append(float(self.h1_h[k]))
                if not want_high and self.h1_l[after].min(initial=np.inf) >= self.h1_l[k]:
                    out.append(float(self.h1_l[k]))
        d1 = self.d1.index.as_unit("ns").asi8
        cur = int(np.searchsorted(d1, now, side="right")) - 1
        if cur >= 1:
            wk = self.d1_week[cur]
            prev = np.flatnonzero(self.d1_week[:cur] < wk)
            if len(prev):
                pw = self.d1_week[prev[-1]]
                days = np.flatnonzero(self.d1_week == pw)
                col = "high_bid" if want_high else "low_bid"
                vals = self.d1[col].to_numpy()[days]
                out.append(float(vals.max() if want_high else vals.min()))
        return out

    def _near_news(self, ts: pd.Timestamp) -> bool:
        w = pd.Timedelta(minutes=self.cfg.news_window_minutes)
        i = int(np.searchsorted(np.array([x.value for x in self.news], dtype=np.int64), (ts - w).value))
        return i < len(self.news) and self.news[i] <= ts + w

    # -- main loop ---------------------------------------------------------
    def run(self, start: date | None = None, end: date | None = None) -> list[Setup]:
        if len(self.t) == 0:
            return []
        first = start or self.t[0].tz_convert(NEW_YORK).date()
        last = end or self.t[-1].tz_convert(NEW_YORK).date()
        out: list[Setup] = []
        day = first
        while day <= last:
            if day.weekday() < 5:
                for session in self.cfg.sessions:
                    out.extend(self.run_session(day, session))
            day += timedelta(days=1)
        return out

    def run_session(self, day: date, session: str) -> list[Setup]:
        cfg = self.cfg
        entry_win: Window = SESSIONS[session][0]
        w0, w1 = entry_win.bounds_utc(day)
        w0, w1 = pd.Timestamp(w0), pd.Timestamp(w1)
        levels = self._levels(day, session)
        if levels is None:
            return []
        i, end_i = self._idx(w0), self._idx(w1)
        results: list[Setup] = []
        while i < end_i:
            found = self._sweep_at(i, levels)
            if found is None:
                i += 1
                continue
            lv, s, extreme = found
            if cfg.entry == "sweep_close":
                setup, resume = self._sweep_order(day, session, lv, i, s, extreme, levels, w1), s + 1
                if setup is not None:
                    results.append(setup)
                    if setup.skip_reason is None:
                        return results
                i = max(resume, i + 1)
                continue
            setup, resume = self._after_sweep(day, session, lv, i, s, extreme, levels, w1)
            if setup is not None:
                results.append(setup)
                if setup.skip_reason is None:
                    return results      # one order per instrument per session
            i = max(resume, i + 1)
        return results

    def _sweep_at(self, i: int, levels: list[Level]):
        """Check candle i for a breach of an unspent level. Returns (level, close-back index, extreme)."""
        if np.isnan(self.atr[i]):
            return None
        breached = [lv for lv in levels if not lv.spent and
                    ((lv.is_high and self.h[i] > lv.price) or (not lv.is_high and self.l[i] < lv.price))]
        if not breached:
            return None
        for lv in breached:
            lv.spent = True
        # the furthest level on each side carries the most liquidity
        highs = sorted([lv for lv in breached if lv.is_high], key=lambda x: -x.price)
        lows = sorted([lv for lv in breached if not lv.is_high], key=lambda x: x.price)
        for lv in highs[:1] + lows[:1]:
            limit = self.cfg.sweep_max_depth_atr * self.atr[i]
            last = min(i + self.cfg.sweep_close_back_candles, len(self.c))
            for s in range(i, last):
                seg = slice(i, s + 1)
                extreme = self.h[seg].max() if lv.is_high else self.l[seg].min()
                if abs(extreme - lv.price) > limit:
                    break
                if (lv.is_high and self.c[s] < lv.price) or (not lv.is_high and self.c[s] > lv.price):
                    return lv, s, float(extreme)
        return None

    def _after_sweep(self, day, session, lv: Level, breach: int, s: int, extreme: float,
                     levels: list[Level], w1: pd.Timestamp):
        cfg = self.cfg
        side = -1 if lv.is_high else 1
        last = min(s + cfg.bos_within_candles, len(self.c) - 2)
        for j in range(s + 1, last + 1):
            if self._close_time(j + 1) > w1:
                return None, j
            # close beyond the sweep extreme cancels
            if (side == -1 and self.c[j] > extreme) or (side == 1 and self.c[j] < extreme):
                return None, j
            swing = self.last_sl[j - 1] if side == -1 else self.last_sh[j - 1]
            body = self.c[j] - self.o[j]
            a = self.atr[j - 1]
            is_bos = (not np.isnan(swing)) and ((side == -1 and self.c[j] < swing) or (side == 1 and self.c[j] > swing))
            is_disp = (side * body) > cfg.displacement_body_atr * a
            if is_bos and is_disp:
                zone = self._zone(j, side, a)
                if zone is not None:
                    return self._order(day, session, lv, breach, s, extreme, j, float(swing), zone, side, levels), j + 2
            # new extreme before the BOS (after the BOS-candle checks above)
            extreme = max(extreme, self.h[j]) if side == -1 else min(extreme, self.l[j])
        return None, last + 1

    def _zone(self, j: int, side: int, a: float) -> FVG | None:
        bullish = side == 1
        min_size = self.cfg.fvg_min_atr * a
        for i in (j + 1, j):   # middle candle j first (closest), then j-1
            f = fvg_at(self.h, self.l, i, bullish)
            if f is not None and f.size >= min_size:
                return f
        return None

    def _order(self, day, session, lv, breach, s, extreme, j, swing, zone: FVG, side, levels) -> Setup:
        cfg = self.cfg
        k = j + 1                              # decision candle
        order_time = self._close_time(k)
        a = float(self.atr[k])
        spread = float(self.spread[k])
        if cfg.entry == "fvg_edge":
            entry = zone.near_edge()
        elif cfg.entry == "fvg_mid":
            entry = zone.midpoint()
        elif cfg.entry == "order_block":
            entry = self._order_block_edge(s, j, side)
        else:
            raise ValueError(cfg.entry)
        sl = extreme - side * (cfg.sl_buffer_atr * a + spread)
        _, w1 = SESSIONS[session][0].bounds_utc(day)
        expiry = min(order_time + pd.Timedelta(minutes=cfg.order_expiry_minutes), pd.Timestamp(w1))
        setup = Setup(self.symbol, session, day, side, lv.name, lv.price, self.t[breach], self.t[s], extreme,
                      self.t[j], swing, zone.top, zone.bottom, order_time, expiry,
                      float(entry) if entry is not None else float("nan"), float(sl), None, None, a, spread)
        if entry is None or np.isnan(setup.entry):
            setup.skip_reason = "no_order_block"
            return setup
        if (side == -1 and setup.entry <= self.c[k]) or (side == 1 and setup.entry >= self.c[k]):
            setup.skip_reason = "price_already_past_entry"
            return setup
        if setup.risk <= 0:
            setup.skip_reason = "bad_stop"
            return setup
        return self._targets_and_filters(setup, side, k, levels)

    def _sweep_order(self, day, session, lv, breach, s, extreme, levels, w1) -> Setup | None:
        """Idea 3: enter at the close of the candle that closed back inside."""
        cfg = self.cfg
        side = -1 if lv.is_high else 1
        order_time = self._close_time(s)
        if order_time >= pd.Timestamp(w1):
            return None
        a, spread = float(self.atr[s]), float(self.spread[s])
        # marketable limit: 1.5 spreads past the bid close, so it fills at once
        # and pays half a spread extra as slippage.
        entry = float(self.c[s] + side * 1.5 * spread)
        sl = extreme - side * (cfg.sl_buffer_atr * a + spread)
        expiry = min(order_time + self.bar, pd.Timestamp(w1))
        setup = Setup(self.symbol, session, day, side, lv.name, lv.price, self.t[breach], self.t[s], extreme,
                      self.t[s], float("nan"), entry, entry, order_time, expiry, entry, float(sl), None, None, a, spread)
        if setup.risk <= 0 or side * (entry - sl) <= 0:
            setup.skip_reason = "bad_stop"
            return setup
        return self._targets_and_filters(setup, side, s, levels)

    def _targets_and_filters(self, setup: Setup, side: int, k: int, levels) -> Setup:
        cfg = self.cfg
        order_time = setup.order_time
        pool = sorted({p for p in self._target_pool(side, k, levels) if side * (p - setup.entry) > 0},
                      key=lambda p: side * (p - setup.entry))
        far = [p for p in pool if side * (p - setup.entry) >= cfg.min_rr * setup.risk]
        if far:
            setup.tp1 = far[0]
            beyond = [p for p in far if side * (p - setup.tp1) > 0]
            setup.tp2 = beyond[0] if beyond else None
        elif cfg.target_fallback_rr:
            setup.tp1 = setup.entry + side * cfg.target_fallback_rr * setup.risk
            setup.tp2 = None
            setup.target_kind = "fixed_rr"
        else:
            setup.skip_reason = "no_target_1_5r"
            return setup
        ok, bv = self.bias.allows(side, order_time) if self.bias else (True, 0)
        setup.bias_value = bv
        if not ok:
            setup.skip_reason = "bias"
            return setup
        if self.news and self._near_news(order_time):
            setup.skip_reason = "news"
            return setup
        return setup

    def _order_block_edge(self, s: int, j: int, side: int) -> float | None:
        """Last opposite-colour candle before the displacement; its near edge."""
        for i in range(j - 1, max(s - 8, 0) - 1, -1):
            up = self.c[i] > self.o[i]
            if side == -1 and up:
                return float(self.l[i])   # price retraces up into it, so its low is reached first
            if side == 1 and not up and self.c[i] < self.o[i]:
                return float(self.h[i])
        return None


def detect(symbol: str, m15: pd.DataFrame, config: StrategyConfig = BASELINE,
           news: list[pd.Timestamp] | None = None, start: date | None = None,
           end: date | None = None) -> list[Setup]:
    return Detector(symbol, m15, config, news).run(start, end)
