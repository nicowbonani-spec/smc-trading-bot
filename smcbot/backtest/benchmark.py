"""Random-entry benchmark (spec v1, sanity checks).

For every real filled trade, one random trade is made: same instrument,
same session window on a random weekday of the same year, random direction,
the same stop size measured in M15 ATR, the same targets in R, the same
exit rules and the same pessimistic fills. If the strategy is not clearly
better than this, the sweep/BOS/FVG logic adds nothing.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

import numpy as np
import pandas as pd

from ..sessions import DAY_ENTRY, LONDON_ENTRY, NY_ENTRY
from ..strategy.indicators import atr as atr_fn
from .costs import Costs
from .fills import Bars, simulate

WINDOWS = {"london": LONDON_ENTRY, "new_york": NY_ENTRY, "day": DAY_ENTRY}


def random_trades(real: pd.DataFrame, m1: pd.DataFrame, m15: pd.DataFrame, costs: Costs,  # m15 = structure frame
                  exit_style: str = "A", fixed_rr: float = 2.0, seed: int = 0) -> pd.DataFrame:
    rng = random.Random(seed)
    bars = Bars(m1)
    a15 = atr_fn(m15["high_bid"].to_numpy(), m15["low_bid"].to_numpy(), m15["close_bid"].to_numpy(), 14)
    t15 = m15.index.as_unit("ns").asi8
    rows = []
    for t in real[real["status"] == "filled"].itertuples():
        year = pd.Timestamp(t.order_time).year
        for _ in range(50):   # find a weekday with data
            d = date(year, 1, 1) + timedelta(days=rng.randrange(365))
            if d.weekday() >= 5:
                continue
            w0, w1 = WINDOWS[t.session].bounds_utc(d)
            minutes = int((w1 - w0).total_seconds() // 60)
            ts = pd.Timestamp(w0) + pd.Timedelta(minutes=rng.randrange(max(minutes - 60, 1)))
            i = bars.idx(ts)
            if i >= len(bars.t) or abs(bars.t[i] - ts.value) > 60e9:
                continue
            k = int(np.searchsorted(t15, ts.value, side="right")) - 2   # last closed M15
            if k < 14 or np.isnan(a15[k]):
                continue
            break
        else:
            continue
        side = rng.choice((1, -1))
        risk = (t.risk / t.atr) * a15[k]
        tick = costs.tick
        entry = (bars.oa[i] + 2 * tick) if side == 1 else (bars.ob[i] - 2 * tick)   # marketable limit
        sl = entry - side * risk
        rr1 = abs(t.tp1 - t.entry) / t.risk
        tp1 = entry + side * rr1 * risk
        tp2 = None if pd.isna(t.tp2) or t.tp2 is None else entry + side * abs(t.tp2 - t.entry) / t.risk * risk
        extreme = sl  # no extreme cancel for random entries
        res = simulate(bars, side, entry, sl, tp1, tp2, pd.Timestamp(bars.t[i], tz="UTC"),
                       pd.Timestamp(bars.t[i], tz="UTC") + pd.Timedelta(minutes=5), extreme, costs,
                       exit_style, fixed_rr)
        if res.status == "filled":
            rows.append({"symbol": t.symbol, "session": t.session, "fill_time": res.fill_time,
                         "exit_time": res.exit_time, "r": res.r, "year": year, "status": "filled"})
    return pd.DataFrame(rows)
