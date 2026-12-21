from datetime import datetime

import numpy as np

from smcbot.data.mt5_history import bars_to_frame
from smcbot.timeutil import BrokerClock


def test_bars_to_frame_converts_time_and_rebuilds_ask():
    wall = datetime(2024, 7, 15, 16, 30)  # 09:30 New York on a NY+7 server
    epoch = int((wall - datetime(1970, 1, 1)).total_seconds())
    rates = np.array([(epoch, 1.1, 1.2, 1.0, 1.15, 50, 12, 0)],
                     dtype=[("time", "<i8"), ("open", "<f8"), ("high", "<f8"), ("low", "<f8"),
                            ("close", "<f8"), ("tick_volume", "<u8"), ("spread", "<i4"), ("real_volume", "<u8")])
    df = bars_to_frame(rates, 0.00001, BrokerClock())
    ts = df.index[0]
    assert ts.tz_convert("America/New_York").hour == 9
    assert np.isclose(df["close_ask"].iloc[0] - df["close_bid"].iloc[0], 0.00012)
    assert np.isclose(df["spread"].iloc[0], 0.00012)


def test_download_passes_server_wall_clock_labelled_utc():
    """The MT5 package shifts naive datetimes by the PC's time zone; aware UTC ones pass unchanged."""
    from datetime import timezone

    from smcbot.data.mt5_history import download_m1

    calls = []

    class FakeMT5:
        TIMEFRAME_M1 = 1

        def symbol_info(self, s):
            return type("I", (), {"point": 0.00001})()

        def copy_rates_range(self, sym, tf, a, b):
            calls.append((a, b))
            return None

    start = datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc)
    download_m1(FakeMT5(), "EURUSD", start, datetime(2026, 12, 21, 19, 0, tzinfo=timezone.utc), BrokerClock())
    a, b = calls[0]
    assert a.tzinfo is not None and a.utcoffset().total_seconds() == 0
    assert (a.hour, b.hour) == (20, 21)          # server = UTC+2 in December (New York + 7)


class _ClockMT5:
    """Fake terminal: symbol -> tick age in seconds, server = UTC+2."""

    def __init__(self, ages, offset_h=2):
        self.ages, self.offset = ages, offset_h

    def symbol_info(self, s):
        return object() if s in self.ages else None

    def symbol_info_tick(self, s):
        import time
        if s not in self.ages:
            return None
        return type("T", (), {"time": int(time.time() + self.offset * 3600 - self.ages[s])})()


def _winter_clock():
    from datetime import timezone

    from smcbot.timeutil import BrokerClock
    clock = BrokerClock()
    return clock, clock.offset_hours_at(datetime.now(timezone.utc))


def test_clock_check_uses_fresh_fx_tick_when_index_is_paused():
    from smcbot.data.mt5_history import check_clock
    clock, off = _winter_clock()
    # USTEC paused for 34 minutes would measure UTC+1.5; EURUSD is fresh
    mt5 = _ClockMT5({"USTEC": 34 * 60, "EURUSD": 3}, offset_h=off)
    assert check_clock(mt5, ["USTEC"], clock) == off


def test_clock_check_refuses_only_stale_ticks_as_not_fresh():
    import pytest

    from smcbot.data.mt5_history import check_clock
    clock, off = _winter_clock()
    mt5 = _ClockMT5({"USTEC": 34 * 60}, offset_h=off)
    with pytest.raises(RuntimeError, match="no fresh tick"):
        check_clock(mt5, "USTEC", clock)


def test_clock_check_still_catches_a_wrong_broker_clock():
    import pytest

    from smcbot.data.mt5_history import check_clock
    clock, off = _winter_clock()
    mt5 = _ClockMT5({"EURUSD": 2}, offset_h=off + 1)
    with pytest.raises(RuntimeError, match="broker offset"):
        check_clock(mt5, ["EURUSD"], clock)
