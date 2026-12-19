"""Pick setups for the Setup Review page and package their charts.

Only in-sample data (2019-2023) is ever sampled. The out-of-sample years
stay unseen until the one final test. Outcomes (win or loss) are left out on
purpose, so the review judges the setup and not the result.
"""
from __future__ import annotations

import random

import numpy as np
import pandas as pd

from ..strategy.detector import Setup

CANDLES_BEFORE = 96      # 24 hours of M15 candles up to the order, so previous-day levels are visible
IN_SAMPLE_END = pd.Timestamp("2024-01-01", tz="UTC")


def setup_id(s: Setup) -> str:
    return f"{s.symbol}-{pd.Timestamp(s.order_time).strftime('%Y%m%d-%H%M')}"


def choose(setups: list[Setup], n: int = 50, seed: int = 2026) -> list[Setup]:
    """Random sample, spread evenly over instruments, from valid in-sample setups."""
    valid = [s for s in setups if s.skip_reason is None and s.order_time < IN_SAMPLE_END]
    by_sym: dict[str, list[Setup]] = {}
    for s in valid:
        by_sym.setdefault(s.symbol, []).append(s)
    rng = random.Random(seed)
    syms = sorted(by_sym)
    picked: list[Setup] = []
    share = {sym: n // len(syms) + (1 if k < n % len(syms) else 0) for k, sym in enumerate(syms)} if syms else {}
    for sym in syms:
        pool = by_sym[sym]
        picked += rng.sample(pool, min(share[sym], len(pool)))
    rng.shuffle(picked)
    return picked


def package(s: Setup, m15: pd.DataFrame) -> dict:
    end = pd.Timestamp(s.order_time)
    win = m15[(m15.index < end)].tail(CANDLES_BEFORE)
    digits = 2 if s.symbol == "XAUUSD" else 3 if s.symbol.endswith("JPY") else 5
    r = lambda x: None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), digits)
    return {
        "id": setup_id(s),
        "symbol": s.symbol,
        "session": s.session,
        "side": s.side,
        "level_name": s.level_name,
        "level": r(s.level_price),
        "breach_time": pd.Timestamp(s.breach_time).isoformat(),
        "bos_time": pd.Timestamp(s.bos_time).isoformat(),
        "order_time": end.isoformat(),
        "extreme": r(s.extreme),
        "bos_swing": r(s.bos_swing),
        "zone": [r(s.zone_bottom), r(s.zone_top)],
        "entry": r(s.entry), "sl": r(s.sl), "tp1": r(s.tp1), "tp2": r(s.tp2),
        "rr1": round(float(s.rr1), 2) if s.rr1 else None,
        "digits": digits,
        "candles": [[t.isoformat(), r(o), r(h), r(l), r(c)] for t, o, h, l, c in
                    zip(win.index, win["open_bid"], win["high_bid"], win["low_bid"], win["close_bid"])],
    }
