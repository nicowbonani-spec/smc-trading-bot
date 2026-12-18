"""Time zone handling.

Rule: every timestamp inside the system is a timezone-aware UTC datetime.
Broker times are converted exactly once, when data is loaded.

Most MT5 brokers used for FX and gold (IC Markets, FTMO and many others) run
their server clock at "New York + 7 hours". That gives UTC+2 in the northern
winter and UTC+3 while the US is on daylight saving time, so every daily
candle closes at 17:00 New York time. In the weeks where the US and Europe
switch on different dates, this is NOT the same as Europe/Athens time, which
is a common bug.

MT5's Python API returns bar times as Unix seconds, but those seconds encode
the server's wall clock, not UTC. `broker_epoch_to_utc` undoes that.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

UTC = timezone.utc
NEW_YORK = ZoneInfo("America/New_York")
LONDON = ZoneInfo("Europe/London")


@dataclass(frozen=True)
class BrokerClock:
    """How a broker's server clock relates to real time.

    mode "ny_plus_7": server wall clock = New York wall clock + 7 hours.
    mode "fixed": server wall clock = UTC + fixed_offset_hours.
    """

    mode: str = "ny_plus_7"
    fixed_offset_hours: float = 0.0

    def server_to_utc(self, server_wall: datetime) -> datetime:
        """Convert a naive server wall-clock time to aware UTC."""
        if server_wall.tzinfo is not None:
            raise ValueError("server_wall must be naive (broker wall clock)")
        if self.mode == "ny_plus_7":
            ny_wall = server_wall - timedelta(hours=7)
            return ny_wall.replace(tzinfo=NEW_YORK).astimezone(UTC)
        if self.mode == "fixed":
            return (server_wall - timedelta(hours=self.fixed_offset_hours)).replace(tzinfo=UTC)
        raise ValueError(f"unknown broker clock mode: {self.mode}")

    def utc_to_server(self, utc_time: datetime) -> datetime:
        """Convert aware UTC to the naive server wall clock."""
        if utc_time.tzinfo is None:
            raise ValueError("utc_time must be timezone-aware")
        if self.mode == "ny_plus_7":
            ny_wall = utc_time.astimezone(NEW_YORK).replace(tzinfo=None)
            return ny_wall + timedelta(hours=7)
        if self.mode == "fixed":
            return utc_time.astimezone(UTC).replace(tzinfo=None) + timedelta(hours=self.fixed_offset_hours)
        raise ValueError(f"unknown broker clock mode: {self.mode}")

    def offset_hours_at(self, utc_time: datetime) -> float:
        """Server offset from UTC, in hours, at a given moment."""
        server = self.utc_to_server(utc_time)
        return (server - utc_time.astimezone(UTC).replace(tzinfo=None)).total_seconds() / 3600


def broker_epoch_to_utc(seconds: pd.Series | list[int], clock: BrokerClock) -> pd.Series:
    """Convert MT5 bar times (server wall clock encoded as epoch seconds) to UTC."""
    wall = pd.to_datetime(pd.Series(seconds), unit="s")  # naive = server wall clock
    if clock.mode == "fixed":
        return (wall - pd.Timedelta(hours=clock.fixed_offset_hours)).dt.tz_localize("UTC")
    ny_wall = wall - pd.Timedelta(hours=7)
    # US clocks change on Sunday 02:00 New York time, while FX and gold are
    # closed, so an ambiguous or missing hour should never contain bars.
    # If one does, fail loudly instead of guessing.
    localized = ny_wall.dt.tz_localize(NEW_YORK, ambiguous="raise", nonexistent="raise")
    return localized.dt.tz_convert("UTC")


def detect_offset_hours(server_now_epoch: int, real_utc_now: datetime) -> float:
    """Measure the live broker offset from a fresh tick time.

    Used at startup to check that the configured BrokerClock matches the
    broker. Rounded to the nearest half hour.
    """
    server_wall = datetime(1970, 1, 1) + timedelta(seconds=server_now_epoch)
    diff = (server_wall - real_utc_now.astimezone(UTC).replace(tzinfo=None)).total_seconds() / 3600
    return round(diff * 2) / 2


def to_utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        raise ValueError("naive datetime: say which time zone it is in")
    return ts.astimezone(UTC)
