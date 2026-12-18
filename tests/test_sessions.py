from datetime import date, datetime, timezone

import pytest

from smcbot.sessions import ASIAN_RANGE, LONDON_RANGE, entry_session, time_exit_utc, trading_day

UTC = timezone.utc


@pytest.mark.parametrize(
    "ts, expected",
    [
        (datetime(2024, 1, 16, 7, 0, tzinfo=UTC), "london"),      # 07:00 London (GMT)
        (datetime(2024, 1, 16, 6, 59, tzinfo=UTC), None),
        (datetime(2024, 7, 16, 6, 0, tzinfo=UTC), "london"),      # 07:00 London (BST)
        (datetime(2024, 7, 16, 10, 0, tzinfo=UTC), None),         # 11:00 London, closed
        (datetime(2024, 1, 16, 13, 30, tzinfo=UTC), "new_york"),  # 08:30 New York (EST)
        (datetime(2024, 7, 16, 12, 30, tzinfo=UTC), "new_york"),  # 08:30 New York (EDT)
        (datetime(2024, 3, 12, 12, 30, tzinfo=UTC), "new_york"),  # US on DST, UK not
        (datetime(2024, 3, 12, 7, 0, tzinfo=UTC), "london"),
        (datetime(2024, 7, 13, 7, 0, tzinfo=UTC), None),          # Saturday
    ],
)
def test_entry_session(ts, expected):
    assert entry_session(ts) == expected


def test_ranges_follow_local_time():
    assert ASIAN_RANGE.bounds_utc(date(2024, 1, 16)) == (
        datetime(2024, 1, 16, 0, tzinfo=UTC), datetime(2024, 1, 16, 6, tzinfo=UTC))
    assert ASIAN_RANGE.bounds_utc(date(2024, 7, 16)) == (
        datetime(2024, 7, 15, 23, tzinfo=UTC), datetime(2024, 7, 16, 5, tzinfo=UTC))
    assert LONDON_RANGE.bounds_utc(date(2024, 7, 16))[1] == datetime(2024, 7, 16, 11, tzinfo=UTC)


def test_time_exit():
    assert time_exit_utc(date(2024, 1, 16)) == datetime(2024, 1, 16, 21, tzinfo=UTC)
    assert time_exit_utc(date(2024, 7, 16)) == datetime(2024, 7, 16, 20, tzinfo=UTC)


def test_trading_day_rolls_at_17_new_york():
    assert trading_day(datetime(2024, 1, 16, 21, 59, tzinfo=UTC)) == date(2024, 1, 16)
    assert trading_day(datetime(2024, 1, 16, 22, 0, tzinfo=UTC)) == date(2024, 1, 17)
