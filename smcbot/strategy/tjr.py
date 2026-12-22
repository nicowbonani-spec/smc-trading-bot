"""Spec v4.1: TJR's 2026 index strategy on S&P 500 and Nasdaq 100.

Source: https://www.youtube.com/watch?v=8PYgFVB0GHE. Rules were fixed on
21 Dec 2026. v4 (commit 54d6412) found none of the four trades shown in the
video; v4.1 corrects the rules against the video days only, not against profit.

Per index and day, on closed M1 / M5 candles (bid):
1. Sweep: price trades through an untouched level (Asia or London session
   high/low, H1 or H4 swing, or an M5
   swing untouched for an hour) between 08:00 and 11:00 New York. Swings that
   are confirmed during the morning are added as they appear.
2. Reversal: the M5 direction flips against the sweep.
3. Retrace: the M1 direction turns against the new M5 direction, or price
   comes back into an M5 fair value gap of the reversal.
4. Entry: the M1 direction turns back, or (after a filled gap) M1 closes beyond
   its last swing. Market order on the next minute.
A new extreme beyond the sweep sends the setup back to step 1. Long and short
setups run side by side; a sweep on the other side does not cancel one.

"Direction" (M5 and M1) flips when a candle closes beyond the last confirmed
opposite swing (break of structure), or closes through every fair value gap
of the current leg (inverse FVG). The leg starts at the last swing before its
extreme.

`TjrConfig.bias_min` / `entry_min` move the whole setup to larger candles (M15
and M5 in the exploration of 22 Dec 2026). "M5" and "M1" in the names below
then stand for the direction and the entry timeframe; all values counted in
candles stay the same.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time

import numpy as np
import pandas as pd

from ..data.candles import resample
from ..sessions import Window
from ..timeutil import LONDON, NEW_YORK
from .indicators import atr as atr_fn
from .structure import swing_flags

MIN = 60_000_000_000
SYMBOLS = ("NSXUSD", "SPXUSD")   # on a tie the Nasdaq is traded


@dataclass(frozen=True)
class TjrConfig:
    bias_min: int = 5             # minutes per candle for the direction
    entry_min: int = 1            # minutes per candle for the entry
    swing_n: int = 2              # M1, M5 and H4 swings
    swing_n_h1: int = 3
    leg: int = 24                 # candles that make up the current leg
    fvg_min_atr: float = 0.1
    h1_lookback: int = 120        # five days
    h4_lookback: int = 60         # ten days
    m5_level_age: int = 12        # an M5 swing is a level once it held for one hour
    m5_level_lookback: int = 288  # one day
    close_tolerance_atr: float = 0.1   # closing this close to the far edge of a gap counts (CFD against futures prices)
    m5_target_lookback: int = 288 # one day of M5 swings as targets
    min_rr: float = 1.0
    exits: str = "levels"         # "levels" (v4.1), "early_1r" or "near_level", see backtest.tjr_test.pick_targets


@dataclass(frozen=True)
class Session:
    name: str
    watch: Window                 # sweeps count from here
    entry: Window


ASIA = Window("asia", LONDON, time(0, 0), time(8, 0))
WATCH = Window("watch", NEW_YORK, time(8, 0), time(11, 0))
ENTRY = Window("entry", NEW_YORK, time(9, 30), time(11, 0))
TJR_SESSION = Session("new_york", WATCH, ENTRY)


def _ns(ts) -> int:
    return pd.Timestamp(ts).as_unit("ns").value


def _after_open(gaps: list[tuple[int, float]], t: int, opened: np.ndarray | None) -> list[float]:
    if opened is not None and opened[t]:
        new = [p for i, p in gaps if opened[i - 1]]
        if new:
            return new
    return [p for _, p in gaps]


def direction(h: np.ndarray, l: np.ndarray, c: np.ndarray, atr: np.ndarray, cfg: TjrConfig,
              opened: np.ndarray | None = None) -> np.ndarray:
    """+1 / -1 / 0 after the close of every candle, from candles up to it only.

    `opened` marks candles from 09:30 New York. After the open, a gap counts
    only if its middle candle is from after the open, unless there is none.
    """
    n, size = cfg.swing_n, len(c)
    sh, sl = swing_flags(h, l, n)
    out = np.zeros(size, dtype=int)
    d, last_h, last_l = 0, np.nan, np.nan
    for t in range(size):
        k = t - 1 - n             # swing confirmed by the previous close
        if k >= 0:
            if sh[k]:
                last_h = h[k]
            if sl[k]:
                last_l = l[k]
        up = d <= 0 and c[t] > last_h
        down = d >= 0 and c[t] < last_l
        a = atr[t - 1] if t else np.nan
        if not (up or down) and d != 0 and not np.isnan(a):
            lo = max(0, t - cfg.leg)
            if d == 1:
                peak = lo + int(np.argmax(h[lo:t]))
                before = np.flatnonzero(sl[lo:min(peak, k + 1)]) if k >= 0 else []
                start = lo + int(before[-1]) if len(before) else lo + int(np.argmin(l[lo:peak + 1]))
                gaps = [(i, h[i - 2]) for i in range(max(start + 1, 2), t) if l[i] - h[i - 2] >= cfg.fvg_min_atr * a and l[i] > h[i - 2]]
                gaps = _after_open(gaps, t, opened)
                down = bool(gaps) and c[t] < min(gaps) + cfg.close_tolerance_atr * a
            else:
                peak = lo + int(np.argmin(l[lo:t]))
                before = np.flatnonzero(sh[lo:min(peak, k + 1)]) if k >= 0 else []
                start = lo + int(before[-1]) if len(before) else lo + int(np.argmax(h[lo:peak + 1]))
                gaps = [(i, l[i - 2]) for i in range(max(start + 1, 2), t) if l[i - 2] - h[i] >= cfg.fvg_min_atr * a and h[i] < l[i - 2]]
                gaps = _after_open(gaps, t, opened)
                up = bool(gaps) and c[t] > max(gaps) - cfg.close_tolerance_atr * a
        d = 1 if up else -1 if down else d
        out[t] = d
    return out


@dataclass
class Signal:
    symbol: str
    day: date
    side: int
    entry_time: pd.Timestamp      # open of the first minute after the signal
    level: str
    sweep_time: pd.Timestamp
    flip_time: pd.Timestamp
    price: float                  # signal close
    stop_base: float              # extreme of the retrace, before the spread buffer
    targets: list[float]          # opposite levels in order of distance
    atr_m5: float


class _Frame:
    def __init__(self, df: pd.DataFrame):
        self.t = df.index.as_unit("ns").asi8
        self.h, self.l, self.c = (df[f"{k}_bid"].to_numpy(float) for k in ("high", "low", "close"))

    def cut(self, a: int, b: int):
        i, j = np.searchsorted(self.t, [a, b])
        return self.t[i:j], self.h[i:j], self.l[i:j], self.c[i:j]


class IndexData:
    def __init__(self, symbol: str, m1: pd.DataFrame, cfg: TjrConfig):
        self.symbol, self.cfg = symbol, cfg
        self.m1 = _Frame(m1)
        self.entry = self.m1 if cfg.entry_min == 1 else _Frame(resample(m1, f"M{cfg.entry_min}"))
        self.m5 = _Frame(resample(m1, f"M{cfg.bias_min}"))
        self.e, self.b = cfg.entry_min * MIN, cfg.bias_min * MIN
        self.h1, self.h4 = resample(m1, "H1"), resample(m1, "H4")

    def _swing_levels(self, df: pd.DataFrame, tf: str, n: int, lookback: int, now: int) -> list[tuple[str, float, bool]]:
        span = pd.Timedelta(hours=1 if tf == "H1" else 4)
        t = df.index.as_unit("ns").asi8
        last = int(np.searchsorted(t, now - span.value, side="right"))    # candles closed by `now`
        lo = max(0, last - lookback)
        h, l = df["high_bid"].to_numpy(float)[lo:last], df["low_bid"].to_numpy(float)[lo:last]
        sh, sl = swing_flags(h, l, n)
        # A level must also be untouched since the swing, up to `now` (M1).
        out = []
        for k in np.flatnonzero(sh | sl):
            _, mh, ml, _ = self.m1.cut(t[lo + k] + span.value, now)
            if sh[k] and mh.max(initial=-np.inf) <= h[k]:
                out.append((f"{tf}_high", float(h[k]), True))
            if sl[k] and ml.min(initial=np.inf) >= l[k]:
                out.append((f"{tf}_low", float(l[k]), False))
        return out

    def levels(self, day: date, session: Session = TJR_SESSION) -> list[tuple[str, float, bool]]:
        """Untouched levels at the start of the watch window (08:00 New York for TJR)."""
        now = _ns(session.watch.bounds_utc(day)[0])
        a0, a1 = (min(_ns(x), now) for x in ASIA.bounds_utc(day))
        out = []
        for name, s, e in (("asia", a0, a1), ("london", a1, now)):
            _, h, l, _ = self.m1.cut(s, e)
            if not len(h):
                continue
            _, ah, al, _ = self.m1.cut(e, now)
            if ah.max(initial=-np.inf) <= h.max():
                out.append((f"{name}_high", float(h.max()), True))
            if al.min(initial=np.inf) >= l.min():
                out.append((f"{name}_low", float(l.min()), False))
        return out + self.swings(now)

    def swings(self, now: int) -> list[tuple[str, float, bool]]:
        """Untouched, confirmed swing levels at this time."""
        return (self._swing_levels(self.h1, "H1", self.cfg.swing_n_h1, self.cfg.h1_lookback, now)
                + self._swing_levels(self.h4, "H4", self.cfg.swing_n, self.cfg.h4_lookback, now)
                + self._m5_levels(now))

    def _m5_levels(self, now: int) -> list[tuple[str, float, bool]]:
        last = int(np.searchsorted(self.m5.t, now - self.b, side="right"))
        lo = max(0, last - self.cfg.m5_level_lookback)
        h, l = self.m5.h[lo:last], self.m5.l[lo:last]
        sh, sl = swing_flags(h, l, self.cfg.swing_n)
        out = []
        for k in np.flatnonzero(sh | sl):
            if now - self.m5.t[lo + k] < (self.cfg.m5_level_age + 1) * self.b:
                continue
            if sh[k] and h[k + 1:].max() <= h[k]:
                out.append((f"M{self.cfg.bias_min}_high", float(h[k]), True))
            if sl[k] and l[k + 1:].min() >= l[k]:
                out.append((f"M{self.cfg.bias_min}_low", float(l[k]), False))
        return out


@dataclass
class _Setup:
    side: int
    level: str
    sweep_t: int
    extreme: float
    stage: int = 1        # 1 swept, 2 M5 turned, 3 retrace seen
    flip_t: int = 0
    start: int = 0        # first M1 index after the M5 flip
    gap: bool = False     # the retrace filled an M5 gap


class _Day:
    """Everything one index needs for one day."""

    def __init__(self, data: IndexData, day: date, session: Session = TJR_SESSION):
        cfg = data.cfg
        self.e, self.b = data.e, data.b
        w0, w1 = (_ns(x) for x in session.watch.bounds_utc(day))
        self.data, self.w0, self.w1 = data, w0, w1
        self.t, self.h, self.l, self.c = data.entry.cut(w0 - 240 * self.e, w1)
        self.t5, self.h5, self.l5, self.c5 = data.m5.cut(w0 - 288 * self.b, w1)
        self.levels = data.levels(day, session)
        bell = _ns(session.entry.bounds_utc(day)[0])
        self.d1 = direction(self.h, self.l, self.c, atr_fn(self.h, self.l, self.c), cfg, self.t >= bell)
        self.sh1, self.sl1 = swing_flags(self.h, self.l, cfg.swing_n)
        self.atr5 = atr_fn(self.h5, self.l5, self.c5)
        self.d5 = direction(self.h5, self.l5, self.c5, self.atr5, cfg, self.t5 >= bell)
        self.live = list(self.levels)
        self.setups: dict[int, _Setup] = {}
        self.at = {int(x): i for i, x in enumerate(self.t)}

    def coverage(self) -> float:
        return float(len(self.data.m1.cut(self.w0, self.w1)[0]) / ((self.w1 - self.w0) / MIN))

    def m5_dir(self, closed_by: int) -> tuple[int, int]:
        """(direction, index) of the last M5 candle closed by this time."""
        k = int(np.searchsorted(self.t5, closed_by - self.b, side="right")) - 1
        return (int(self.d5[k]), k) if k >= 0 else (0, -1)

    def step(self, minute: int) -> list[_Setup]:
        """Process one closed M1 candle. Returns the setups that confirm an entry on it."""
        i = self.at.get(minute)
        if i is None:
            return []
        if minute > self.w0 and (minute - self.w0) % self.b == 0:     # new swings, known at this minute's open
            known = {(lv[1], lv[2]) for lv in self.live}
            self.live += [lv for lv in self.data.swings(minute) if (lv[1], lv[2]) not in known]
        close_t = minute + self.e
        hit = [lv for lv in self.live if (self.h[i] > lv[1] if lv[2] else self.l[i] < lv[1])]
        if hit:
            self.live = [lv for lv in self.live if lv not in hit]
        for side in (-1, 1):
            mine = [lv for lv in hit if lv[2] == (side == -1)]
            edge = self.h[i] if side == -1 else self.l[i]
            old = self.setups.get(side)
            if mine:
                name = (max if side == -1 else min)(mine, key=lambda x: x[1])[0]
                self.setups[side] = _Setup(side, name, minute, edge)
            elif old and side * (old.extreme - edge) > 0:
                old.extreme, old.stage = edge, 1
        d5, k = self.m5_dir(close_t)
        new_m5 = k >= 1 and self.t5[k] + self.b == close_t
        return [s for s in self.setups.values() if self._advance(s, i, k, d5, new_m5, close_t)]

    def _advance(self, s: _Setup, i: int, k: int, d5: int, new_m5: bool, close_t: int) -> bool:
        if s.stage == 1:
            if new_m5 and d5 == s.side and self.d5[k - 1] != s.side:
                s.stage, s.flip_t, s.start, s.gap = 2, close_t, i + 1, False
            return False
        if d5 != s.side:
            s.stage = 1
            return False
        if s.stage == 2:
            s.gap = self._gap_filled(s, i, k)
            if self.d1[i] == -s.side or s.gap:
                s.stage = 3
            return False
        turned = self.d1[i] == s.side and self.d1[i - 1] == -s.side
        if turned or (s.gap and self._m1_break(s, i)):
            s.stage = 2                 # if this one is not taken, a new retrace is needed
            return True
        return False

    def _gap_filled(self, s: _Setup, i: int, k: int) -> bool:
        """This minute trades into an M5 gap of the reversal that was untouched until now."""
        first = int(np.searchsorted(self.t5, s.sweep_t - self.b, side="right"))
        for j in range(max(first + 2, 2), k + 1):
            top, bottom = (self.l5[j], self.h5[j - 2]) if s.side == 1 else (self.l5[j - 2], self.h5[j])
            if top - bottom < self.data.cfg.fvg_min_atr * self.atr5[j] or top <= bottom:
                continue
            a = int(np.searchsorted(self.t, self.t5[j] + self.b))
            if s.side == 1 and self.l[i] <= top and self.l[a:i].min(initial=np.inf) > top:
                return True
            if s.side == -1 and self.h[i] >= bottom and self.h[a:i].max(initial=-np.inf) < bottom:
                return True
        return False

    def _m1_break(self, s: _Setup, i: int) -> bool:
        """M1 closes beyond its last confirmed swing, formed after the M5 flip."""
        last = i - 1 - self.data.cfg.swing_n
        flags, px = (self.sh1, self.h) if s.side == 1 else (self.sl1, self.l)
        ks = np.flatnonzero(flags[s.start:last + 1])
        return bool(len(ks)) and s.side * (self.c[i] - px[s.start + ks[-1]]) > 0

    def signal(self, day: date, minute: int, s: _Setup) -> Signal | None:
        cfg, side, i = self.data.cfg, s.side, self.at[minute]
        price = float(self.c[i])
        # The retrace starts at the best price since the flip; the stop goes behind its extreme.
        lo_i, seg = s.start, slice(s.start, i)
        if i > lo_i:
            lo_i += int(np.argmin(self.l[seg]) if side == -1 else np.argmax(self.h[seg]))
        seg = slice(lo_i, i + 1)
        stop = float(self.h[seg].max() if side == -1 else self.l[seg].min())
        _, k = self.m5_dir(minute + self.e)
        want_high = side == 1
        pool = {lv[1] for lv in self.live if lv[2] == want_high}
        lo = max(0, k + 1 - cfg.m5_target_lookback)
        h5, l5 = self.h5[lo:k + 1], self.l5[lo:k + 1]
        flags = swing_flags(h5, l5, cfg.swing_n)[0 if want_high else 1]
        for j in np.flatnonzero(flags):
            a, _ = np.searchsorted(self.t, [self.t5[lo + j] + self.b, minute])
            if want_high and max(h5[j + 1:].max(initial=-np.inf), self.h[a:i + 1].max(initial=-np.inf)) <= h5[j]:
                pool.add(float(h5[j]))
            if not want_high and min(l5[j + 1:].min(initial=np.inf), self.l[a:i + 1].min(initial=np.inf)) >= l5[j]:
                pool.add(float(l5[j]))
        targets = sorted((p for p in pool if side * (p - price) > 0), key=lambda p: side * (p - price))
        if not targets or side * (price - stop) <= 0:
            return None
        ts = lambda x: pd.Timestamp(x, tz="UTC")  # noqa: E731
        return Signal(self.data.symbol, day, side, ts(minute + self.e), s.level, ts(s.sweep_t), ts(s.flip_t),
                      price, stop, targets, float(self.atr5[k]))


def day_signals(data: dict[str, IndexData], day: date, min_coverage: float = 0.95,
                symbols: tuple[str, ...] = SYMBOLS, session: Session = TJR_SESSION) -> list[Signal] | None:
    """All valid signals of a day in time order (the first tradable one is taken). None: not enough data.

    All `symbols` must point the same way; on a tie the first one is traded."""
    days = {s: _Day(data[s], day, session) for s in symbols}
    if any(d.coverage() < min_coverage for d in days.values()):
        return None
    e0, e1 = (_ns(x) for x in session.entry.bounds_utc(day))
    first = days[symbols[0]]
    out = []
    for minute in range(first.w0, first.w1, first.e):
        fired = [(s, st) for s in symbols for st in days[s].step(minute)]
        if not (e0 <= minute < e1):
            continue
        for s, st in fired:
            if any(days[o].m5_dir(minute + first.e)[0] != st.side for o in symbols if o != s):
                continue
            sig = days[s].signal(day, minute, st)
            if sig is not None:
                out.append(sig)
    return out
