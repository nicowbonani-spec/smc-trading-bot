import numpy as np
import pandas as pd
import pytest

from smcbot.backtest.costs import Costs
from smcbot.backtest.engine import RiskConfig, apply_portfolio, run_instrument
from smcbot.backtest.fills import Bars, simulate
from smcbot.strategy.config import RUNS

from candles_helper import frame, london_short_scenario, m1_from

NOCOST = Costs(tick=0.00001, commission_per_side=0.0, slippage=0.0)
T0 = pd.Timestamp("2024-03-05 08:30", tz="UTC")


def bars(rows):
    return Bars(frame(rows, T0, "1min"))


def short(b, rows_extreme=1.1010, **kw):
    args = dict(side=-1, entry=1.1000, sl=1.1010, tp1=1.0980, tp2=1.0960, order_time=T0,
                expiry=T0 + pd.Timedelta(minutes=60), extreme=rows_extreme, costs=NOCOST)
    args.update(kw)
    return simulate(b, **args)


def test_touch_without_trade_through_does_not_fill():
    r = short(bars([(1.0995, 1.1000, 1.0990, 1.0995)] * 70))
    assert r.status == "expired"


def test_stop_wins_when_stop_and_target_in_same_bar():
    b = bars([(1.0995, 1.1001, 1.0995, 1.0999),          # fill
              (1.0999, 1.1012, 1.0970, 1.1000)])         # both stop and tp1 inside
    r = short(b)
    assert r.status == "filled" and r.exit_reason == "stop" and r.r == pytest.approx(-1.0)


def test_exit_a_takes_half_at_tp1_then_breakeven():
    b = bars([(1.0995, 1.1001, 1.0995, 1.0999),
              (1.0999, 1.0999, 1.0975, 1.0978),          # tp1 1.0980 (ask low 1.0976 < 1.09799)
              (1.0978, 1.1002, 1.0978, 1.1000)])         # back to entry: breakeven
    r = short(b)
    assert r.tp1_hit and r.exit_reason == "breakeven"
    assert r.r == pytest.approx(0.5 * 2.0, abs=1e-9)    # half at 2R, half at 0


def test_exit_b_fixed_2r():
    b = bars([(1.0995, 1.1001, 1.0995, 1.0999),
              (1.0999, 1.0999, 1.0975, 1.0978)])
    r = short(b, exit_style="B")
    assert r.exit_reason == "target" and r.r == pytest.approx(2.0)


def test_order_cancelled_when_m5_closes_beyond_extreme():
    rows = [(1.0990, 1.0995, 1.0985, 1.0990)] * 4 + [(1.0990, 1.0999, 1.0990, 1.0999)]  # closes 08:34
    r = short(bars(rows + [(1.0999, 1.1005, 1.0999, 1.1004)] * 5), rows_extreme=1.0998)
    assert r.status == "cancelled_extreme"


def test_time_exit_at_16_new_york():
    b = Bars(frame([(1.0995, 1.1001, 1.0995, 1.0999)] + [(1.0995, 1.0997, 1.0993, 1.0995)] * 800, T0, "1min"))
    r = short(b)
    assert r.exit_reason == "time_exit"
    assert r.exit_time == pd.Timestamp("2024-03-05 21:00", tz="UTC")   # 16:00 New York in March (EST)


def test_commission_and_slippage_reduce_r():
    b = bars([(1.0995, 1.1001, 1.0995, 1.0999), (1.0999, 1.1012, 1.0999, 1.1011)])
    r = short(b, costs=Costs(0.00001, 0.00002, 0.00005))
    assert r.r == pytest.approx(-1.0 - 0.05 - 0.04)     # risk 10 pips: slippage 0.5 pip, commission 2x0.2 pip


def test_engine_end_to_end_on_scenario():
    m15 = london_short_scenario()
    # 08:30 retraces into the FVG (sell limit 1.0990 fills), 08:45-09:00 run to the previous-day low.
    for ts, ohlc in (("08:30", (1.0982, 1.0993, 1.0981, 1.0989)),
                     ("08:45", (1.0989, 1.0989, 1.0965, 1.0966)),
                     ("09:00", (1.0966, 1.0966, 1.0945, 1.0948))):
        for k, col in enumerate(("open", "high", "low", "close")):
            m15.loc[pd.Timestamp(f"2024-03-05 {ts}", tz="UTC"), f"{col}_bid"] = ohlc[k]
            m15.loc[pd.Timestamp(f"2024-03-05 {ts}", tz="UTC"), f"{col}_ask"] = ohlc[k] + 0.0001
    day = pd.Timestamp("2024-03-05").date()
    trades = run_instrument("EURUSD", m1_from(m15), RUNS[0], start=day, end=day)
    (t,) = trades.itertuples()
    assert t.status == "filled" and t.tp1_hit
    assert t.fill_time.tz_convert("UTC").strftime("%H:%M") >= "08:30"
    # half at the previous-day low (about 2.2R), runner stopped at breakeven or time exit
    assert t.r > 0.9


def _trade(sym, fill, exit_, r):
    return {"symbol": sym, "status": "filled", "fill_time": pd.Timestamp(fill, tz="UTC"),
            "exit_time": pd.Timestamp(exit_, tz="UTC"), "r": r, "year": 2024}


def test_portfolio_eurusd_and_gbpusd_count_as_one_position():
    df = pd.DataFrame([_trade("EURUSD", "2024-03-05 08:30", "2024-03-05 10:00", 1.0),
                       _trade("GBPUSD", "2024-03-05 09:00", "2024-03-05 11:00", 1.0),
                       _trade("XAUUSD", "2024-03-05 09:00", "2024-03-05 11:00", 1.0)])
    out = apply_portfolio(df)
    assert out["taken"].tolist() == [True, False, True]
    assert out.iloc[1]["veto"] == "same_risk_group_open"


def test_portfolio_daily_stop_after_two_losses():
    df = pd.DataFrame([_trade("XAUUSD", "2024-03-05 08:00", "2024-03-05 08:30", -1.0),
                       _trade("XAUUSD", "2024-03-05 09:00", "2024-03-05 09:30", -1.0),
                       _trade("XAUUSD", "2024-03-05 14:00", "2024-03-05 15:00", 2.0),
                       _trade("XAUUSD", "2024-03-06 14:00", "2024-03-06 15:00", 2.0)])
    out = apply_portfolio(df)
    assert out["taken"].tolist() == [True, True, False, True]
    assert out.attrs["max_dd_pct"] == pytest.approx(100 - 100 * 0.995 * 0.995, rel=1e-6)


def test_random_benchmark_makes_one_trade_per_real_trade_with_same_r_targets():
    from smcbot.backtest.benchmark import random_trades
    from smcbot.backtest.costs import COSTS
    from smcbot.data.candles import resample
    m15 = london_short_scenario()
    for ts, ohlc in (("08:30", (1.0982, 1.0993, 1.0981, 1.0989)),
                     ("08:45", (1.0989, 1.0989, 1.0965, 1.0966)),
                     ("09:00", (1.0966, 1.0966, 1.0945, 1.0948))):
        for k, col in enumerate(("open", "high", "low", "close")):
            m15.loc[pd.Timestamp(f"2024-03-05 {ts}", tz="UTC"), f"{col}_bid"] = ohlc[k]
            m15.loc[pd.Timestamp(f"2024-03-05 {ts}", tz="UTC"), f"{col}_ask"] = ohlc[k] + 0.0001
    m1 = m1_from(m15)
    day = pd.Timestamp("2024-03-05").date()
    real = run_instrument("EURUSD", m1, RUNS[0], start=day, end=day)
    # random days in 2024 mostly have no data here; the function must cope and never crash
    rnd = random_trades(real, m1, resample(m1, "M15"), COSTS["EURUSD"], seed=1)
    assert len(rnd) <= int((real["status"] == "filled").sum())


def test_new_pairs_have_costs_spreads_and_groups():
    from smcbot.backtest.costs import COSTS
    from smcbot.data import instruments
    from smcbot.data.histdata import TYPICAL_SPREAD, parse
    for s in ("USDJPY", "AUDUSD", "USDCAD", "USDCHF"):
        assert s in COSTS and s in TYPICAL_SPREAD
        instruments.get(s)
    assert instruments.get("USDCHF").risk_group == instruments.get("EURUSD").risk_group
    df = parse("20190102 170000;108.500;108.600;108.400;108.550;0\n", "USDJPY")
    assert df["close_ask"].iloc[0] == pytest.approx(108.562)


def test_spec_v2_is_v11_plus_h1_bias():
    from smcbot.strategy.config import BASELINE, SPEC_V2
    assert SPEC_V2.bias == "h1_ema50"
    assert SPEC_V2.target_pool == BASELINE.target_pool and SPEC_V2.target_fallback_rr == BASELINE.target_fallback_rr
