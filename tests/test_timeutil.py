from datetime import datetime, timezone

import pandas as pd
import pytest

from smcbot.timeutil import BrokerClock, broker_epoch_to_utc, detect_offset_hours

UTC = timezone.utc
CLOCK = BrokerClock()  # New York + 7h


@pytest.mark.parametrize(
    "server_wall, expected_utc, offset",
    [
        # Northern winter: server = UTC+2
        (datetime(2024, 1, 15, 10, 0), datetime(2024, 1, 15, 8, 0, tzinfo=UTC), 2),
        # Northern summer: server = UTC+3
        (datetime(2024, 7, 15, 10, 0), datetime(2024, 7, 15, 7, 0, tzinfo=UTC), 3),
        # US already on summer time, Europe not yet (11-29 March 2024):
        # broker follows New York, so UTC+3. Europe/Athens would say UTC+2.
        (datetime(2024, 3, 12, 10, 0), datetime(2024, 3, 12, 7, 0, tzinfo=UTC), 3),
        # Europe back on winter time, US not yet (28 Oct - 3 Nov 2024): UTC+3
        (datetime(2024, 10, 29, 10, 0), datetime(2024, 10, 29, 7, 0, tzinfo=UTC), 3),
        # US back on winter time: UTC+2
        (datetime(2024, 11, 5, 10, 0), datetime(2024, 11, 5, 8, 0, tzinfo=UTC), 2),
    ],
)
def test_server_to_utc_across_dst(server_wall, expected_utc, offset):
    assert CLOCK.server_to_utc(server_wall) == expected_utc
    assert CLOCK.offset_hours_at(expected_utc) == offset
    assert CLOCK.utc_to_server(expected_utc) == server_wall


def test_daily_candle_opens_at_17_new_york():
    # Server midnight = 17:00 New York, all year round
    for d in (datetime(2024, 1, 10), datetime(2024, 3, 12), datetime(2024, 7, 10), datetime(2024, 10, 30)):
        utc = CLOCK.server_to_utc(d)
        ny = utc.astimezone(__import__("zoneinfo").ZoneInfo("America/New_York"))
        assert (ny.hour, ny.minute) == (17, 0)


def test_broker_epoch_series_matches_scalar():
    walls = [datetime(2024, 1, 15, 10, 0), datetime(2024, 3, 12, 10, 0), datetime(2024, 7, 15, 10, 0)]
    epochs = [int((w - datetime(1970, 1, 1)).total_seconds()) for w in walls]
    got = broker_epoch_to_utc(epochs, CLOCK)
    assert list(got) == [pd.Timestamp(CLOCK.server_to_utc(w)) for w in walls]


def test_epoch_is_not_utc():
    """The old bot's bug: treating MT5 bar seconds as UTC."""
    wall = datetime(2024, 7, 15, 16, 30)  # 09:30 New York
    epoch = int((wall - datetime(1970, 1, 1)).total_seconds())
    naive_wrong = pd.to_datetime(epoch, unit="s", utc=True)
    right = broker_epoch_to_utc([epoch], CLOCK)[0]
    assert right.tz_convert("America/New_York").hour == 9
    assert (naive_wrong - right) == pd.Timedelta(hours=3)


def test_fixed_clock():
    clock = BrokerClock(mode="fixed", fixed_offset_hours=2)
    assert clock.server_to_utc(datetime(2024, 7, 1, 12)) == datetime(2024, 7, 1, 10, tzinfo=UTC)


def test_naive_inputs_rejected():
    with pytest.raises(ValueError):
        CLOCK.utc_to_server(datetime(2024, 1, 1))
    with pytest.raises(ValueError):
        CLOCK.server_to_utc(datetime(2024, 1, 1, tzinfo=UTC))


def test_detect_offset():
    real = datetime(2024, 7, 15, 7, 0, 3, tzinfo=UTC)
    server_epoch = int((datetime(2024, 7, 15, 10, 0, 0) - datetime(1970, 1, 1)).total_seconds())
    assert detect_offset_hours(server_epoch, real) == 3
