import numpy as np
import pandas as pd
import pytest

from smcbot.research import nasdaq_fit as nf
from smcbot.research import nasdaq_ride


def flat_market(days=3, price=10_000.0):
    idx = pd.date_range("2021-03-01 00:00", periods=days * 1440, freq="1min", tz="America/New_York").tz_convert("UTC")
    return pd.DataFrame({f"{x}_bid": price for x in ("open", "high", "low", "close")}, index=idx)


def test_flat_trade_pays_spread_and_slippage_both_ways():
    mk = nf.Market(flat_market())
    for side in (1, -1):
        t = nf.run_trade(mk, "A", side, 100, 200, 40.0)
        assert t.r == pytest.approx(-4 / 40)


def test_stop_fills_at_the_worse_open_after_a_gap():
    m1 = flat_market()
    m1.iloc[150:] = 9_900.0
    t = nf.run_trade(nf.Market(m1), "A", 1, 100, 200, 40.0)
    assert t.exit_i == 150
    assert t.r == pytest.approx((9_900 - 1 - 10_003) / 40)


def test_signals_do_not_change_when_the_future_changes():
    rng = np.random.default_rng(1)
    m1 = flat_market(days=120)
    path = 10_000 * np.exp(np.cumsum(rng.normal(0, 3e-4, len(m1))))
    for x in ("open", "high", "low", "close"):
        m1[f"{x}_bid"] = path
    cut = 100 * 1440
    changed = m1.copy()
    changed.iloc[cut:] *= 1.05
    for part in (nf.breakout_days, nf.buy_the_dip, nasdaq_ride.ride_to_close):
        old, new = ([(t.side, t.entry_i, t.stop_dist) for t in part(nf.Market(x)) if t.entry_i < cut - 1440 * 5]
                    for x in (m1, changed))
        assert old and old == new


def days(pnl, low=None):
    return pd.DataFrame({"pnl": pnl, "low": low if low is not None else np.minimum(pnl, 0)})


def test_challenge_outcomes():
    assert nf.challenge(days([4.0, 3.0, 3.0]))[0] == "passed"
    assert nf.challenge(days([10.0]))[0] == "open"                       # best-day rule
    assert nf.challenge(days([1.0], [-3.0]))[0] == "daily loss"
    assert nf.challenge(days([5.0] + [-2.0] * 5))[0] == "max loss"       # trails the peak of +5


def test_no_trade_is_held_across_a_hole_in_the_data():
    rng = np.random.default_rng(2)
    m1 = flat_market(days=200)
    path = 10_000 * np.exp(np.cumsum(rng.normal(0, 3e-4, len(m1))))
    for x in ("open", "high", "low", "close"):
        m1[f"{x}_bid"] = path
    day = (m1.index - m1.index[0]).days
    mk = nf.Market(m1[(day < 90) | (day >= 120)])
    hole = int(np.argmax(np.diff(mk.times.values)))
    trades = nf.breakout_days(mk) + nf.buy_the_dip(mk)
    assert trades and mk.daily["block"].nunique() == 2
    assert not [t for t in trades if t.entry_i <= hole < t.exit_i]


def test_ride_moves_the_stop_to_entry_after_one_r():
    m1 = flat_market()
    m1.iloc[110:150] = 10_060.0
    m1.iloc[150:] = 9_900.0
    mk = nf.Market(m1)
    entry = 10_000 * (1 + 1.5 * nasdaq_ride.SPREAD_SHARE)
    t = nasdaq_ride.ride(mk, 10_000.0, 100, 200, 40.0)
    slip = 10_000 * nasdaq_ride.SPREAD_SHARE / 2
    assert (t.entry, t.exit_i) == (pytest.approx(entry), 150)
    assert t.r == pytest.approx((9_900 - slip - entry) / 40)      # gap below the entry stop
