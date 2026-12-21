"""Spec v4: TJR's 2026 index strategy on S&P 500 and Nasdaq 100.

Source: https://www.youtube.com/watch?v=8PYgFVB0GHE. Rules were fixed on
21 Dec 2026 before any index data was loaded.

Per index and day, on closed M1 / M5 candles (bid):
1. Sweep: price trades through an untouched level (Asia or London session
   high/low, H1 or H4 swing) between 08:00 and 10:30 New York.
2. Reversal: the M5 direction flips against the sweep.
3. Retrace: the M1 direction turns against the new M5 direction.
4. Entry: the M1 direction turns back. Market order on the next minute.
A new extreme beyond the sweep sends the setup back to step 1.

"Direction" (M5 and M1) flips when a candle closes beyond the last confirmed
opposite swing (break of structure), or closes through every fair value gap
of the current leg (inverse FVG).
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
    swing_n: int = 2              # M1, M5 and H4 swings
    swing_n_h1: int = 3
    leg: int = 24                 # candles that make up the current leg
    fvg_min_atr: float = 0.1
    h1_lookback: int = 120        # five days
    h4_lookback: int = 60         # ten days
    m5_target_lookback: int = 288 # one day of M5 swings as targets
    min_rr: float = 1.0


ASIA = Window("asia", LONDON, time(0, 0), time(8, 0))
WATCH = Window("watch", NEW_YORK, time(8, 0), time(10, 30))
ENTRY = Window("entry", NEW_YORK, time(9, 30), time(10, 30))


def _ns(ts) -> int:
    return pd.Timestamp(ts).as_unit("ns").value


def direction(h: np.ndarray, l: np.ndarray, c: np.ndarray, atr: np.ndarray, cfg: TjrConfig) -> np.ndarray:
    """+1 / -1 / 0 after the close of every candle, from candles up to it only."""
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
                start = lo + int(np.argmin(l[lo:t]))
                gaps = [h[i - 2] for i in range(start + 2, t) if l[i] - h[i - 2] >= cfg.fvg_min_atr * a and l[i] > h[i - 2]]
                down = bool(gaps) and c[t] < min(gaps)
            else:
                start = lo + int(np.argmax(h[lo:t]))
                gaps = [l[i - 2] for i in range(start + 2, t) if l[i - 2] - h[i] >= cfg.fvg_min_atr * a and h[i] < l[i - 2]]
                up = bool(gaps) and c[t] > max(gaps)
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
        self.m5 = _Frame(resample(m1, "M5"))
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

    def levels(self, day: date) -> list[tuple[str, float, bool]]:
        """Untouched levels at 08:00 New York."""
        now = _ns(WATCH.bounds_utc(day)[0])
        a0, a1 = (_ns(x) for x in ASIA.bounds_utc(day))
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
        out += self._swing_levels(self.h1, "H1", self.cfg.swing_n_h1, self.cfg.h1_lookback, now)
        out += self._swing_levels(self.h4, "H4", self.cfg.swing_n, self.cfg.h4_lookback, now)
        return out


class _Day:
    """Everything one index needs for one day."""

    def __init__(self, data: IndexData, day: date):
        cfg = data.cfg
        w0, w1 = (_ns(x) for x in WATCH.bounds_utc(day))
        self.data, self.w0, self.w1 = data, w0, w1
        self.t, self.h, self.l, self.c = data.m1.cut(w0 - 240 * MIN, w1)
        self.t5, self.h5, self.l5, self.c5 = data.m5.cut(w0 - 1440 * MIN, w1)
        self.levels = data.levels(day)
        self.d1 = direction(self.h, self.l, self.c, atr_fn(self.h, self.l, self.c), cfg)
        self.atr5 = atr_fn(self.h5, self.l5, self.c5)
        self.d5 = direction(self.h5, self.l5, self.c5, self.atr5, cfg)
        self.live = list(self.levels)
        self.side = 0
        self.stage = 0
        self.at = {int(x): i for i, x in enumerate(self.t)}

    def coverage(self) -> float:
        return float((self.t >= self.w0).sum() / ((self.w1 - self.w0) / MIN))

    def m5_dir(self, closed_by: int) -> tuple[int, int]:
        """(direction, index) of the last M5 candle closed by this time."""
        k = int(np.searchsorted(self.t5, closed_by - 5 * MIN, side="right")) - 1
        return (int(self.d5[k]), k) if k >= 0 else (0, -1)

    def step(self, minute: int) -> bool:
        """Process one closed M1 candle. True when the M1 direction confirms an entry."""
        i = self.at.get(minute)
        if i is None:
            return False
        close_t = minute + MIN
        hit = [lv for lv in self.live if (self.h[i] > lv[1] if lv[2] else self.l[i] < lv[1])]
        if hit:
            self.live = [lv for lv in self.live if lv not in hit]
            if len({lv[2] for lv in hit}) == 2:      # both sides in one minute: no information
                self.stage = 0
                return False
            is_high = hit[0][2]
            self.side, self.stage = (-1 if is_high else 1), 1
            self.level = (max if is_high else min)(hit, key=lambda x: x[1])[0]
            self.extreme = self.h[i] if is_high else self.l[i]
            self.sweep_t = minute
        elif self.stage and (self.h[i] > self.extreme if self.side == -1 else self.l[i] < self.extreme):
            self.extreme = self.h[i] if self.side == -1 else self.l[i]
            self.stage = 1
        if not self.stage:
            return False
        d5, k = self.m5_dir(close_t)
        new_m5 = k >= 1 and self.t5[k] + 5 * MIN == close_t
        if self.stage == 1:
            if new_m5 and d5 == self.side and self.d5[k - 1] != self.side:
                self.stage, self.flip_t, self.start = 2, close_t, i + 1
            return False
        if d5 != self.side:
            self.stage = 1
            return False
        if self.stage == 2:
            if self.d1[i] == -self.side:
                self.stage = 3
            return False
        if self.d1[i] == self.side:
            self.stage = 2          # if this one is not taken, a new retrace is needed
            return True
        return False

    def signal(self, day: date, minute: int) -> Signal | None:
        cfg, side, i = self.data.cfg, self.side, self.at[minute]
        price = float(self.c[i])
        seg = slice(self.start, i + 1)
        stop = float(self.h[seg].max() if side == -1 else self.l[seg].min())
        _, k = self.m5_dir(minute + MIN)
        want_high = side == 1
        pool = {lv[1] for lv in self.live if lv[2] == want_high}
        lo = max(0, k + 1 - cfg.m5_target_lookback)
        h5, l5 = self.h5[lo:k + 1], self.l5[lo:k + 1]
        flags = swing_flags(h5, l5, cfg.swing_n)[0 if want_high else 1]
        for j in np.flatnonzero(flags):
            a, _ = np.searchsorted(self.t, [self.t5[lo + j] + 5 * MIN, minute])
            if want_high and max(h5[j + 1:].max(initial=-np.inf), self.h[a:i + 1].max(initial=-np.inf)) <= h5[j]:
                pool.add(float(h5[j]))
            if not want_high and min(l5[j + 1:].min(initial=np.inf), self.l[a:i + 1].min(initial=np.inf)) >= l5[j]:
                pool.add(float(l5[j]))
        targets = sorted((p for p in pool if side * (p - price) > 0), key=lambda p: side * (p - price))
        if not targets or side * (price - stop) <= 0:
            return None
        ts = lambda x: pd.Timestamp(x, tz="UTC")  # noqa: E731
        return Signal(self.data.symbol, day, side, ts(minute + MIN), self.level, ts(self.sweep_t), ts(self.flip_t),
                      price, stop, targets, float(self.atr5[k]))


def day_signals(data: dict[str, IndexData], day: date, min_coverage: float = 0.95) -> list[Signal] | None:
    """All valid signals of a day in time order (the first tradable one is taken). None: not enough data."""
    days = {s: _Day(data[s], day) for s in SYMBOLS}
    if any(d.coverage() < min_coverage for d in days.values()):
        return None
    e0, e1 = (_ns(x) for x in ENTRY.bounds_utc(day))
    first = days[SYMBOLS[0]]
    out = []
    for minute in range(first.w0, first.w1, MIN):
        fired = [s for s in SYMBOLS if days[s].step(minute)]
        if not (e0 <= minute < e1):
            continue
        for s in fired:
            other = days[SYMBOLS[1] if s == SYMBOLS[0] else SYMBOLS[0]]
            if other.m5_dir(minute + MIN)[0] != days[s].side:
                continue
            sig = days[s].signal(day, minute)
            if sig is not None:
                out.append(sig)
    return out
