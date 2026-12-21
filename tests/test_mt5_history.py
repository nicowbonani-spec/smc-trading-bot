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
