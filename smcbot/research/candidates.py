"""Research candidates (19 Dec 2026): four strategies taken from the literature,
with rules fixed before any test. See scripts/run_research.py.

C1 trend_donchian   Daily Donchian breakout, all 7 instruments (Hurst, Ooi &
                    Pedersen; Turtle rules). Long when the daily close is above
                    the highest high of the previous 55 days, short below the
                    lowest low. Stop 2x ATR(20, daily). Exit at the next open
                    after a daily close beyond the 20-day low (long) / high.
C2 fx_fix_reversal  Krohn, Mueller & Whelan (JF 2024): the USD rises in the
                    hour before the Tokyo 9:55 JST and London 16:00 fixes and
                    falls in the hour after. 6 FX pairs. Long USD from fix-60
                    to the fix, short USD from the fix to fix+60. Protective
                    stop 0.5x daily ATR(14).
C3 london_breakout  Asian range 00:00-06:00 London. 07:00-10:00 London: buy
                    stop 1 tick above the range high, sell stop 1 tick below
                    the low, first one wins. Stop at the other side of the
                    range, target 1x range height. Only if the range is
                    0.25-1.0x the previous daily ATR(14). Exit 16:00 New York.
                    All 7 instruments.
C4 gold_overnight   Gold rises outside US hours (Blose et al. 2018). Long
                    XAUUSD at 18:00 New York, exit 08:00 London. Protective
                    stop 1x daily ATR(14). Comparison: the same long held in
                    the day, 08:00 London to 16:00 New York.

Fills are pessimistic like the main backtester: market entries and time exits
pay half the typical spread as slippage, stop entries fill at the level or a
worse open plus slippage, if stop and target are in one M1 bar the stop wins,
no target on the fill bar. Commission both sides. Holding overnight costs an
assumed swap of 0.5 bp of price per night for FX and 1.5 bp for gold, three
nights on Wednesdays.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

from ..backtest.costs import Costs
from ..backtest.fills import Bars
from ..data.candles import resample
from ..strategy.indicators import atr as atr_fn
from ..timeutil import LONDON, NEW_YORK, UTC

TOKYO = __import__("zoneinfo").ZoneInfo("Asia/Tokyo")
FX = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF"]
ALL = ["XAUUSD", *FX]
SWAP_BP = {"XAUUSD": 1.5}
DEFAULT_SWAP_BP = 0.5


@dataclass
class Plan:
    symbol: str
    session: str
    side: int                      # +1 long, -1 short (for stop entries: the side that triggered)
    start: pd.Timestamp            # market entry time, or start of the stop-order window
    exit_ts: pd.Timestamp          # time exit
    stop_dist: float               # price distance of the stop from the entry
    target_r: float | None = None  # target in R, None = no target
    levels: tuple | None = None    # stop entry: (buy level, sell level, window end)


def d1_frame(m1: pd.DataFrame) -> pd.DataFrame:
    d1 = resample(m1, "D1")
    d1["close_time"] = (d1.index.tz_convert(NEW_YORK) + pd.DateOffset(days=1)).tz_convert(UTC)
    d1["atr14"] = atr_fn(d1["high_bid"].to_numpy(), d1["low_bid"].to_numpy(), d1["close_bid"].to_numpy(), 14)
    d1["atr20"] = atr_fn(d1["high_bid"].to_numpy(), d1["low_bid"].to_numpy(), d1["close_bid"].to_numpy(), 20)
    return d1


def _nights(t0: pd.Timestamp, t1: pd.Timestamp) -> int:
    """Rollovers (17:00 New York) between t0 and t1, Wednesdays count 3."""
    n = 0
    d = t0.tz_convert(NEW_YORK).normalize() + pd.Timedelta(hours=17)
    if d <= t0:
        d += pd.Timedelta(days=1)
    while d <= t1:
        if d.weekday() < 5:
            n += 3 if d.weekday() == 2 else 1
        d += pd.Timedelta(days=1)
    return n


def simulate(bars: Bars, plan: Plan, side: int, costs: Costs, cost_mult: float = 1.0) -> dict | None:
    """One trade on M1 bars. Returns None if no fill."""
    tick, slip = costs.tick, costs.slippage * cost_mult
    comm = costs.commission_per_side * cost_mult
    n = len(bars.t)
    i = bars.idx(plan.start)
    if i >= n:
        return None
    if plan.levels is None:
        entry = (bars.oa[i] + slip) if side == 1 else (bars.ob[i] - slip)
        fill = i
    else:
        buy, sell, w_end = plan.levels
        end = bars.idx(w_end)
        fill = None
        while i < min(end, n):
            up = bars.ha[i] >= buy + tick
            dn = bars.lb[i] <= sell - tick
            if up and dn:
                return None          # both sides in one minute: ambiguous, skip
            if (side == 1 and up) or (side == -1 and dn):
                fill = i
                break
            if up or dn:             # the other side triggered first: no trade for this side
                return None
            i += 1
        if fill is None:
            return None
        entry = (max(buy, bars.oa[i]) + slip) if side == 1 else (min(sell, bars.ob[i]) - slip)
    sl = entry - side * plan.stop_dist
    tp = None if plan.target_r is None else entry + side * plan.target_r * plan.stop_dist
    t_exit = plan.exit_ts.value
    i = fill
    reason = "end_of_data"
    px = None
    while i < n:
        t = bars.t[i]
        if t >= t_exit:
            px = (bars.ob[i] - slip) if side == 1 else (bars.oa[i] + slip)
            reason = "time_exit"
            break
        if side == 1 and bars.lb[i] <= sl:
            px = (min(sl, bars.ob[i]) if i > fill else sl) - slip
            reason = "stop"
            break
        if side == -1 and bars.ha[i] >= sl:
            px = (max(sl, bars.oa[i]) if i > fill else sl) + slip
            reason = "stop"
            break
        if tp is not None and i > fill:
            if (side == 1 and bars.hb[i] >= tp + tick) or (side == -1 and bars.la[i] <= tp - tick):
                px, reason = tp, "target"
                break
        i += 1
    if px is None:
        i = n - 1
        px = bars.cb[i] if side == 1 else bars.ca[i]
    fill_ts = pd.Timestamp(bars.t[fill], tz="UTC")
    exit_ts = pd.Timestamp(bars.t[i], tz="UTC")
    risk = plan.stop_dist
    swap = SWAP_BP.get(plan.symbol, DEFAULT_SWAP_BP) * 1e-4 * entry * _nights(fill_ts, exit_ts) * cost_mult
    gross = side * (px - entry)
    r = (gross - 2 * comm - swap) / risk
    return {"symbol": plan.symbol, "session": plan.session, "side": side, "status": "filled",
            "fill_time": fill_ts, "exit_time": exit_ts, "exit_reason": reason, "entry": entry,
            "r": r, "r_gross": gross / risk, "move_bp": gross / entry * 1e4,
            "year": fill_ts.year}


# --- plan builders ---------------------------------------------------------------

def plans_trend(symbol: str, m1: pd.DataFrame, start: date, end: date, entry_n: int = 55, exit_n: int = 20) -> list[Plan]:
    d1 = d1_frame(m1)
    h, l, c = d1["high_bid"].to_numpy(), d1["low_bid"].to_numpy(), d1["close_bid"].to_numpy()
    out, k, pos = [], entry_n, None
    while k < len(d1) - 1:
        hi_e, lo_e = h[k - entry_n:k].max(), l[k - entry_n:k].min()
        ct = d1["close_time"].iloc[k]
        if pos is None:
            side = 1 if c[k] > hi_e else -1 if c[k] < lo_e else 0
            if side and start <= ct.date() <= end and not np.isnan(d1["atr20"].iloc[k]):
                # find the exit: first later close beyond the exit channel
                j = k + 1
                while j < len(d1):
                    hi_x, lo_x = h[j - exit_n:j].max(), l[j - exit_n:j].min()
                    if (side == 1 and c[j] < lo_x) or (side == -1 and c[j] > hi_x):
                        break
                    j += 1
                exit_ts = d1["close_time"].iloc[min(j, len(d1) - 1)] if j < len(d1) else pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=30)
                out.append(Plan(symbol, "daily", side, ct, exit_ts, 2.0 * float(d1["atr20"].iloc[k])))
                pos = j
        if pos is not None and k >= pos:
            pos = None
        k += 1
    return out


def plans_fix(symbol: str, m1: pd.DataFrame, start: date, end: date) -> list[Plan]:
    d1 = d1_frame(m1)
    usd_side = 1 if symbol.startswith("USD") else -1    # side that is long USD
    d1_close = pd.DatetimeIndex(d1["close_time"]).as_unit("ns").asi8
    atrs = d1["atr14"].to_numpy()
    out = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            for name, tz, t in (("tokyo_fix", TOKYO, time(9, 55)), ("london_fix", LONDON, time(16, 0))):
                fix = pd.Timestamp(datetime.combine(day, t, tzinfo=tz)).tz_convert(UTC)
                k = int(np.searchsorted(d1_close, fix.value, side="right")) - 1
                if k < 14 or np.isnan(atrs[k]):
                    continue
                stop = 0.5 * float(atrs[k])
                hr = pd.Timedelta(hours=1)
                out.append(Plan(symbol, name + "_pre", usd_side, fix - hr, fix, stop))
                out.append(Plan(symbol, name + "_post", -usd_side, fix, fix + hr, stop))
        day += timedelta(days=1)
    return out


def plans_breakout(symbol: str, m1: pd.DataFrame, start: date, end: date) -> list[Plan]:
    d1 = d1_frame(m1)
    d1_close = pd.DatetimeIndex(d1["close_time"]).as_unit("ns").asi8
    atrs = d1["atr14"].to_numpy()
    t = m1.index.as_unit("ns").asi8
    hb, lb = m1["high_bid"].to_numpy(), m1["low_bid"].to_numpy()
    out = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            r0 = pd.Timestamp(datetime.combine(day, time(0, 0), tzinfo=LONDON)).tz_convert(UTC)
            r1 = pd.Timestamp(datetime.combine(day, time(6, 0), tzinfo=LONDON)).tz_convert(UTC)
            w0 = pd.Timestamp(datetime.combine(day, time(7, 0), tzinfo=LONDON)).tz_convert(UTC)
            w1 = pd.Timestamp(datetime.combine(day, time(10, 0), tzinfo=LONDON)).tz_convert(UTC)
            ex = pd.Timestamp(datetime.combine(day, time(16, 0), tzinfo=NEW_YORK)).tz_convert(UTC)
            a, b = np.searchsorted(t, r0.value), np.searchsorted(t, r1.value)
            k = int(np.searchsorted(d1_close, r0.value, side="right")) - 1
            if b - a >= 240 and k >= 14 and not np.isnan(atrs[k]):
                hi, lo = float(hb[a:b].max()), float(lb[a:b].min())
                rng = hi - lo
                if 0.25 * atrs[k] <= rng <= 1.0 * atrs[k]:
                    for side in (1, -1):   # both stop orders; simulate keeps the one that fills first
                        out.append(Plan(symbol, "london", side, w0, ex, rng, 1.0, (hi, lo, w1)))
        day += timedelta(days=1)
    return out


def plans_gold(m1: pd.DataFrame, start: date, end: date, day_version: bool = False) -> list[Plan]:
    d1 = d1_frame(m1)
    d1_close = pd.DatetimeIndex(d1["close_time"]).as_unit("ns").asi8
    atrs = d1["atr14"].to_numpy()
    out = []
    day = start
    while day <= end:
        if day_version:
            ok = day.weekday() < 5
            t0 = pd.Timestamp(datetime.combine(day, time(8, 0), tzinfo=LONDON)).tz_convert(UTC)
            t1 = pd.Timestamp(datetime.combine(day, time(16, 0), tzinfo=NEW_YORK)).tz_convert(UTC)
        else:
            ok = day.weekday() in (6, 0, 1, 2, 3)    # Sun-Thu evenings
            t0 = pd.Timestamp(datetime.combine(day, time(18, 0), tzinfo=NEW_YORK)).tz_convert(UTC)
            t1 = pd.Timestamp(datetime.combine(day + timedelta(days=1), time(8, 0), tzinfo=LONDON)).tz_convert(UTC)
        k = int(np.searchsorted(d1_close, t0.value, side="right")) - 1
        if ok and k >= 14 and not np.isnan(atrs[k]):
            out.append(Plan("XAUUSD", "gold_day" if day_version else "gold_overnight", 1, t0, t1, float(atrs[k])))
        day += timedelta(days=1)
    return out


def run_plans(plans: list[Plan], bars: Bars, costs: Costs, cost_mult: float = 1.0,
              random_side_seed: int | None = None) -> pd.DataFrame:
    """Simulate plans. One position per instrument at a time. With a seed, every
    trade gets a random direction (random-entry benchmark, same times and exits)."""
    rng = random.Random(random_side_seed) if random_side_seed is not None else None
    rows, busy = [], None
    # breakout plans come in pairs (both sides): keep the one that fills
    i = 0
    plans = sorted(plans, key=lambda p: p.start)
    while i < len(plans):
        group = [plans[i]]
        if plans[i].levels is not None and i + 1 < len(plans) and plans[i + 1].start == plans[i].start \
                and plans[i + 1].levels is not None:
            group.append(plans[i + 1])
            i += 1
        i += 1
        if busy is not None and group[0].start < busy:
            continue
        best = None
        for p in group:
            res = simulate(bars, p, p.side, costs, cost_mult)
            if res is not None and (best is None or res["fill_time"] < best[1]["fill_time"]):
                best = (p, res)
        if best is None:
            continue
        p, res = best
        if rng is not None:
            side = rng.choice((1, -1))
            if p.levels is not None:
                # random direction from the same fill time: enter at market there
                p = Plan(p.symbol, p.session, side, res["fill_time"], p.exit_ts, p.stop_dist, p.target_r)
            res = simulate(bars, p, side, costs, cost_mult)
            if res is None:
                continue
        rows.append(res)
        busy = res["exit_time"]
    return pd.DataFrame(rows)
