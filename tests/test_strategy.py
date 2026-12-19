from datetime import date

import numpy as np
import pandas as pd
import pytest

from smcbot.strategy.config import BASELINE, RUNS
from smcbot.strategy.detector import Detector, detect
from smcbot.strategy.indicators import atr
from smcbot.strategy.structure import fvg_at, last_confirmed, swing_flags

from candles_helper import frame, flat, london_short_scenario

DAY = date(2024, 3, 5)


def T(s):
    return pd.Timestamp(f"2024-03-05 {s}", tz="UTC")


# --- indicators and structure ------------------------------------------------

def test_atr_is_wilder_and_nan_before_n():
    h = np.array([2.0] * 20)
    l = np.array([1.0] * 20)
    c = np.array([1.5] * 20)
    a = atr(h, l, c, 14)
    assert np.isnan(a[12]) and a[13] == pytest.approx(1.0) and a[19] == pytest.approx(1.0)


def test_swing_needs_strictly_higher_and_is_confirmed_n_later():
    high = np.array([1, 2, 3, 9, 3, 2, 1, 1, 1], float)
    low = high - 0.5
    sh, sl = swing_flags(high, low, 3)
    assert sh[3] and sh.sum() == 1
    price, where = last_confirmed(high, sh, 3)
    assert np.isnan(price[5]) and price[6] == 9 and where[6] == 3
    # an equal high next to it is not a swing
    high2 = np.array([1, 2, 3, 9, 9, 2, 1, 1, 1], float)
    assert swing_flags(high2, high2 - 0.5, 3)[0].sum() == 0


def test_fvg_bullish_and_bearish():
    h = np.array([1.0, 1.5, 2.0]); l = np.array([0.5, 0.9, 1.2])
    f = fvg_at(h, l, 2, bullish=True)
    assert f and f.bottom == 1.0 and f.top == 1.2 and f.near_edge() == 1.2 and f.middle == 1
    assert fvg_at(h, l, 2, bullish=False) is None
    h = np.array([2.0, 1.5, 1.0]); l = np.array([1.8, 0.9, 0.5])
    f = fvg_at(h, l, 2, bullish=False)
    assert f and f.top == 1.8 and f.bottom == 1.0 and f.near_edge() == 1.0


# --- the full setup ----------------------------------------------------------

def _setups(df, cfg=BASELINE):
    return [s for s in detect("EURUSD", df, cfg, start=DAY, end=DAY)]


def test_london_short_setup_is_found_with_exact_prices():
    (s,) = _setups(london_short_scenario())
    assert s.skip_reason is None
    assert s.session == "london" and s.side == -1
    assert s.level_price == pytest.approx(1.1003)
    assert s.breach_time == T("07:45") and s.bos_time == T("08:00")
    assert s.extreme == pytest.approx(1.1006)
    assert s.bos_swing == pytest.approx(1.0998)
    assert (s.zone_top, s.zone_bottom) == pytest.approx((1.1001, 1.0990))
    assert s.entry == pytest.approx(1.0990)            # near edge of a bearish FVG
    assert s.order_time == T("08:30")                  # close of the candle after the BOS
    assert s.expiry == T("09:30")                      # 12 M5 candles
    assert s.sl == pytest.approx(1.1006 + 0.2 * s.atr + 0.0001)
    assert s.tp1 == pytest.approx(1.0950)              # previous-day low, >= 1.5R
    assert s.rr1 >= 1.5


def test_no_lookahead_cutting_data_after_the_order_gives_same_setup():
    full = london_short_scenario()
    (a,) = _setups(full)
    cut = full[full.index < a.order_time]               # only candles closed by order time
    (b,) = _setups(cut)
    assert a.to_dict() == b.to_dict()


def _edit(df, ts, ohlc):
    df = df.copy()
    for k, col in enumerate(("open", "high", "low", "close")):
        df.loc[T(ts), f"{col}_bid"] = ohlc[k]
        df.loc[T(ts), f"{col}_ask"] = ohlc[k] + 0.0001
    return df


def test_no_sweep_if_price_closes_above_the_level_for_two_candles():
    df = london_short_scenario()
    df = _edit(df, "07:45", (1.1002, 1.1006, 1.1001, 1.1005))   # closes above 1.1003
    df = _edit(df, "08:00", (1.1005, 1.1006, 1.1004, 1.1005))   # still above: breakout
    assert all(s.breach_time != T("07:45") for s in _setups(df))


def test_sweep_too_deep_is_a_breakout():
    df = london_short_scenario()
    df = _edit(df, "07:45", (1.1002, 1.1030, 1.1001, 1.1001))   # 27 pips past, ATR ~6
    assert _setups(df) == []


def test_bos_without_displacement_gives_no_setup():
    df = london_short_scenario()
    df = _edit(df, "08:00", (1.0999, 1.1001, 1.0985, 1.0996))   # small body, closes below swing
    df = _edit(df, "08:15", (1.0996, 1.0997, 1.0994, 1.0995))
    assert [s for s in _setups(df) if s.skip_reason is None] == []


def test_no_target_far_enough_skips_the_trade():
    df = london_short_scenario()
    df = _edit(pd.DataFrame(df), "08:15", df.loc[T("08:15"), ["open_bid", "high_bid", "low_bid", "close_bid"]].tolist())
    mon = pd.Timestamp("2024-03-04 10:00", tz="UTC")
    for col in ("low_bid", "low_ask"):
        df.loc[mon, col] = 1.0997 if col == "low_bid" else 1.0998   # remove the deep previous-day low
    from smcbot.strategy.config import SPEC_V1
    (s,) = _setups(df, SPEC_V1)
    assert s.skip_reason == "no_target_1_5r"
    (s,) = _setups(df)                       # baseline v1.1 falls back to a fixed 2R target
    assert s.skip_reason is None and s.target_kind == "fixed_rr"


def test_entry_variants():
    df = london_short_scenario()
    mid = next(c for c in RUNS if c.entry == "fvg_mid")
    (s,) = _setups(df, mid)
    assert s.entry == pytest.approx((1.1001 + 1.0990) / 2)
    ob = next(c for c in RUNS if c.entry == "order_block")
    (s,) = _setups(df, ob)
    assert s.entry == pytest.approx(1.1000)   # 07:30 is the last up candle; its low


def test_bias_filters_block_shorts_in_an_uptrend():
    df = london_short_scenario()
    # Make the whole Monday trend up so the H1 EMA50 sits below price on Tuesday morning.
    up = np.linspace(-0.0060, 0.0, 4 * 8 + 96)
    n = len(up)
    for col in ("open", "high", "low", "close"):
        for side in ("bid", "ask"):
            df.iloc[:n, df.columns.get_loc(f"{col}_{side}")] += up
    cfg = next(c for c in RUNS if c.bias == "h1_ema50")
    setups = _setups(df, cfg)
    assert setups and all(s.skip_reason == "bias" for s in setups if s.side == -1)


def test_six_runs_change_one_thing_each():
    assert len(RUNS) == 6
    base = RUNS[0]
    for cfg in RUNS[1:]:
        diffs = [f for f in ("bias", "entry", "exit_style") if getattr(cfg, f) != getattr(base, f)]
        assert len(diffs) == 1


def _no_deep_prev_low(df):
    mon = pd.Timestamp("2024-03-04 10:00", tz="UTC")
    df.loc[mon, "low_bid"], df.loc[mon, "low_ask"] = 1.0997, 1.0998
    return df


def test_fallback_target_uses_fixed_2r_when_no_liquidity_is_far_enough():
    from smcbot.strategy.config import COUNT_VARIANTS
    cfg = next(c for c in COUNT_VARIANTS if c.name == "fix1_fallback_2r")
    (s,) = _setups(_no_deep_prev_low(london_short_scenario()), cfg)
    assert s.skip_reason is None and s.target_kind == "fixed_rr"
    assert s.tp1 == pytest.approx(s.entry - 2.0 * s.risk) and s.tp2 is None


def test_extended_pool_finds_last_week_low():
    from smcbot.strategy.config import COUNT_VARIANTS
    df = _no_deep_prev_low(london_short_scenario())
    # add a previous week (Mon 26 Feb - Fri 1 Mar 2024) with a low at 1.0900
    prev = frame(flat(4 * 24 * 5), pd.Timestamp("2024-02-25 22:00", tz="UTC"))
    prev.iloc[200, prev.columns.get_loc("low_bid")] = 1.0900
    prev.iloc[200, prev.columns.get_loc("low_ask")] = 1.0901
    df = pd.concat([prev[prev.index < df.index[0]], df])
    cfg = next(c for c in COUNT_VARIANTS if c.name == "fix2_extended_targets")
    (s,) = _setups(df, cfg)
    assert s.skip_reason is None and s.tp1 == pytest.approx(1.0900)


def test_idea3_enters_at_the_close_of_the_sweep_candle():
    from smcbot.strategy.config import IDEAS
    cfg = IDEAS[2]
    (s,) = _setups(london_short_scenario(), cfg)
    assert s.skip_reason is None and s.side == -1
    assert s.order_time == pd.Timestamp("2024-03-05 08:00", tz="UTC")     # close of the 07:45 sweep candle
    assert s.entry == pytest.approx(1.1001 - 1.5 * 0.0001)
    assert s.sl > 1.1006 and s.tp1 < s.entry


def test_idea2_needs_close_back_on_the_breach_candle_and_bigger_displacement():
    from smcbot.strategy.config import IDEAS
    cfg = IDEAS[1]
    assert cfg.sessions == ("london",) and cfg.sweep_close_back_candles == 1
    # the scenario's displacement body (15 pips) vs ATR decides; it must not crash
    _setups(london_short_scenario(), cfg)


def test_idea1_runs_on_h1_candles():
    from smcbot.data.candles import resample
    from smcbot.strategy.config import IDEAS
    from smcbot.strategy.detector import detect
    h1 = resample(london_short_scenario(), "H1")
    out = detect("EURUSD", h1, IDEAS[0])
    assert all(s.session == "day" for s in out)


def test_ideas_change_one_thing_each_and_have_no_bias():
    from smcbot.strategy.config import BASELINE, IDEAS
    assert [c.name for c in IDEAS] == ["idea1_h1_structure", "idea2_a_plus_london", "idea3_sweep_reversal"]
    assert all(c.bias == "none" and c.target_pool == BASELINE.target_pool for c in IDEAS)
