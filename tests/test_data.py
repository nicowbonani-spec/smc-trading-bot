from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from smcbot.data import instruments
from smcbot.data.candles import resample
from smcbot.data.dukascopy import decode_day, day_url, encode_day, merge_bid_ask
from smcbot.data.quality import first_fridays, gap_report, nfp_alignment

UTC = timezone.utc
EUR = instruments.get("EURUSD")
GOLD = instruments.get("XAUUSD")


def _m1(start, minutes, base=1.1, step=0.0001, vol=1.0):
    idx = pd.date_range(start, periods=minutes, freq="1min", tz="UTC", name="time")
    close = base + np.arange(minutes) * step
    return pd.DataFrame({"open": close - step / 2, "high": close + step, "low": close - step,
                         "close": close, "volume": vol}, index=idx)


def test_url_month_is_zero_based():
    assert day_url(EUR, date(2024, 1, 5), "bid").endswith("/EURUSD/2024/00/05/BID_candles_min_1.bi5")
    assert day_url(GOLD, date(2024, 12, 31), "ask").endswith("/XAUUSD/2024/11/31/ASK_candles_min_1.bi5")


def test_encode_decode_roundtrip():
    day = date(2024, 3, 12)
    df = _m1(datetime(2024, 3, 12, 0, 0, tzinfo=UTC), 120)
    back = decode_day(encode_day(df, EUR, day), EUR, day)
    assert len(back) == 120
    assert np.allclose(back["close"].to_numpy(), df["close"].to_numpy(), atol=1e-5)
    assert back.index[0] == df.index[0]


def test_decode_drops_zero_volume_and_handles_empty():
    day = date(2024, 3, 12)
    df = _m1(datetime(2024, 3, 12, tzinfo=UTC), 10)
    df.loc[df.index[:4], "volume"] = 0
    assert len(decode_day(encode_day(df, EUR, day), EUR, day)) == 6
    assert decode_day(b"", EUR, day).empty


def _bid_ask(start, minutes):
    bid = _m1(start, minutes)
    ask = bid.copy()
    ask[["open", "high", "low", "close"]] += 0.00012
    return merge_bid_ask(bid, ask)


def test_resample_m5_and_spread():
    m1 = _bid_ask(datetime(2024, 1, 16, 8, 0, tzinfo=UTC), 30)
    m5 = resample(m1, "M5")
    assert len(m5) == 6
    first = m5.iloc[0]
    assert first["open_bid"] == m1.iloc[0]["open_bid"]
    assert first["close_bid"] == m1.iloc[4]["close_bid"]
    assert first["high_bid"] == m1.iloc[:5]["high_bid"].max()
    assert np.isclose(first["spread"], 0.00012)


def test_d1_starts_at_17_new_york():
    # Two days of data around a broker-day boundary in January (17:00 NY = 22:00 UTC)
    m1 = _bid_ask(datetime(2024, 1, 16, 20, 0, tzinfo=UTC), 240)
    d1 = resample(m1, "D1")
    assert list(d1.index) == [pd.Timestamp("2024-01-15 22:00", tz="UTC"), pd.Timestamp("2024-01-16 22:00", tz="UTC")]
    # In July the boundary is 21:00 UTC
    m1 = _bid_ask(datetime(2024, 7, 16, 20, 0, tzinfo=UTC), 120)
    assert pd.Timestamp("2024-07-16 21:00", tz="UTC") in resample(m1, "D1").index


def test_gap_report_finds_hole_and_ignores_weekend():
    # Tuesday-Wednesday with a 30-minute hole
    m1 = _bid_ask(datetime(2024, 1, 16, 0, 0, tzinfo=UTC), 2 * 24 * 60)
    m1 = m1.drop(m1.index[600:630])
    rep = gap_report(m1, "EURUSD")
    assert rep.missing_minutes == 30
    assert rep.long_gaps == [(pd.Timestamp("2024-01-16 10:00", tz="UTC"), 30)]
    # Friday 17:00 NY to Sunday 17:00 NY is not a gap
    wk = _bid_ask(datetime(2024, 1, 19, 12, 0, tzinfo=UTC), 60 * 10)
    wk = wk[(wk.index < "2024-01-19 22:00")]
    sun = _bid_ask(datetime(2024, 1, 21, 22, 0, tzinfo=UTC), 60)
    rep = gap_report(pd.concat([wk, sun]), "EURUSD")
    assert rep.missing_minutes == 0


def test_gold_daily_break_is_not_a_gap():
    m1 = _bid_ask(datetime(2024, 1, 16, 20, 0, tzinfo=UTC), 240)
    m1 = m1[~((m1.index >= "2024-01-16 22:00") & (m1.index < "2024-01-16 23:00"))]
    assert gap_report(m1, "XAUUSD").missing_minutes == 0
    assert gap_report(m1, "EURUSD").missing_minutes == 60


def test_first_fridays():
    assert first_fridays(date(2024, 1, 1), date(2024, 3, 31)) == [date(2024, 1, 5), date(2024, 2, 2), date(2024, 3, 1)]


def test_nfp_alignment_detects_shift():
    start, end = date(2024, 1, 1), date(2024, 8, 31)
    frames = []
    rng = np.random.default_rng(1)
    for day in first_fridays(start, end):
        lo = pd.Timestamp(datetime(day.year, day.month, day.day, 6, 0)).tz_localize("America/New_York").tz_convert("UTC")
        m1 = _bid_ask(lo, 360)
        noise = rng.uniform(0.00005, 0.0002, len(m1))
        m1["high_bid"] = m1["close_bid"] + noise
        m1["low_bid"] = m1["close_bid"] - noise
        spike = lo + pd.Timedelta(hours=2, minutes=30)
        m1.loc[spike, "high_bid"] += 0.003
        frames.append(m1)
    good = pd.concat(frames)
    assert nfp_alignment(good, start, end).passed()
    shifted = good.copy()
    shifted.index = shifted.index + pd.Timedelta(hours=1)
    assert not nfp_alignment(shifted, start, end).passed()


def test_us_holidays():
    from smcbot.data.calendar import good_friday, us_holidays
    h = us_holidays(2024)
    assert good_friday(2024) == date(2024, 3, 29)
    assert date(2024, 5, 27) in h and date(2024, 7, 4) in h and date(2024, 6, 19) in h
    assert date(2024, 1, 15) in h  # MLK
    assert date(2021, 12, 24) in us_holidays(2021)  # Christmas observed on Friday


def test_gold_holiday_early_close_not_a_gap():
    # Memorial Day 2024: gold stops 13:00 New York (17:00 UTC), reopens 18:00 NY (22:00 UTC)
    m1 = _bid_ask(datetime(2024, 5, 27, 12, 0, tzinfo=UTC), 14 * 60)
    m1 = m1[~((m1.index >= "2024-05-27 17:00") & (m1.index < "2024-05-27 22:00"))]
    assert gap_report(m1, "XAUUSD").missing_minutes == 0


def test_gap_periods_and_pass_rules():
    from smcbot.data.quality import gap_periods
    m1 = _bid_ask(datetime(2024, 1, 16, 0, 0, tzinfo=UTC), 2 * 24 * 60)
    m1 = m1.drop(m1.index[600:607])
    assert gap_periods(m1, "EURUSD") == [(pd.Timestamp("2024-01-16 10:00", tz="UTC"),
                                          pd.Timestamp("2024-01-16 10:07", tz="UTC"))]
    rep = gap_report(m1, "EURUSD")
    assert rep.passed() and rep.usable_with_mask()


def test_day_after_thanksgiving():
    from smcbot.data.calendar import us_holidays
    assert date(2024, 11, 29) in us_holidays(2024)
