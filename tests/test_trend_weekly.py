import numpy as np
import pandas as pd

from smcbot.research import trend_weekly as T


def _tables(drifts, seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2009-01-01", "2012-01-01", freq="1h", tz="UTC", inclusive="left")
    idx = idx[idx.tz_convert("America/New_York").weekday < 5]
    out = {}
    for s, d in drifts.items():
        c = 100 * np.exp(np.cumsum(rng.normal(d, 0.002, len(idx))))
        o = np.r_[c[0], c[:-1]]
        df = pd.DataFrame({"open_bid": o, "high_bid": np.maximum(o, c), "low_bid": np.minimum(o, c), "close_bid": c}, index=idx)
        for n in ("open", "high", "low", "close"):
            df[f"{n}_ask"] = df[f"{n}_bid"] + 0.01
        df["volume_bid"], df["spread"] = 1.0, 0.01
        out[s] = T.daily_table(s, df)
    return out


def test_trend_system_profits_from_a_clear_trend_and_respects_vol_cap():
    tabs = _tables({"SPXUSD": 0.0003, "XAUUSD": -0.0003})
    r = T.backtest(tabs, "2010-06-01", "2011-12-31")
    assert r["sharpe"] > 1 and r["vol"] < 0.08


def test_random_signs_do_not_profit_on_driftless_data():
    tabs = _tables({"SPXUSD": 0.0, "GRXEUR": 0.0, "EURUSD": 0.0})
    r = T.backtest(tabs, "2010-06-01", "2011-12-31", random_seed=1)
    assert r["sharpe"] < 1.0


def test_monday_execution_prices_exist():
    tabs = _tables({"SPXUSD": 0.0})
    t = tabs["SPXUSD"]
    mondays = t[pd.DatetimeIndex(t.index).weekday == 0]
    assert mondays["exec_bid"].notna().mean() > 0.9
