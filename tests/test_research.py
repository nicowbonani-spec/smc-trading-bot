from datetime import date

import pandas as pd
import pytest

from candles_helper import flat, frame
from smcbot.backtest.costs import COSTS
from smcbot.backtest.fills import Bars
from smcbot.research import candidates as C


def _m1(n=60 * 24 * 3):
    return frame(flat(n, 1.1000, 0.0), pd.Timestamp("2019-03-04 00:00", tz="UTC"), "1min")


def test_flat_market_trade_loses_exactly_the_costs():
    m1 = _m1()
    p = C.Plan("EURUSD", "x", 1, pd.Timestamp("2019-03-04 10:00", tz="UTC"),
               pd.Timestamp("2019-03-04 11:00", tz="UTC"), 0.0010)
    r = C.simulate(Bars(m1), p, 1, COSTS["EURUSD"])
    c = COSTS["EURUSD"]
    expected = -(0.0001 + 2 * c.slippage + 2 * c.commission_per_side) / 0.0010
    assert r["r"] == pytest.approx(expected) and r["exit_reason"] == "time_exit"


def test_nights_counts_wednesday_triple():
    t0 = pd.Timestamp("2019-03-05 12:00", tz="UTC")   # Tuesday
    t1 = pd.Timestamp("2019-03-07 12:00", tz="UTC")   # Thursday
    assert C._nights(t0, t1) == 1 + 3


def test_stop_entry_fills_above_the_level_only():
    rows = flat(60 * 8, 1.1000, 0.0001) + [(1.1000, 1.1010, 1.0999, 1.1009)] + flat(600, 1.1009, 0.0001)
    m1 = frame(rows, pd.Timestamp("2019-03-04 00:00", tz="UTC"), "1min")
    p = C.Plan("EURUSD", "london", 1, pd.Timestamp("2019-03-04 07:00", tz="UTC"),
               pd.Timestamp("2019-03-04 21:00", tz="UTC"), 0.0005, 1.0,
               (1.1004, 1.0990, pd.Timestamp("2019-03-04 10:00", tz="UTC")))
    r = C.simulate(Bars(m1), p, 1, COSTS["EURUSD"])
    assert r is not None and r["fill_time"] == pd.Timestamp("2019-03-04 08:00", tz="UTC")
    assert r["entry"] >= 1.1004
