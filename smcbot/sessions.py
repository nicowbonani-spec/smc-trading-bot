"""Trading sessions and liquidity windows, defined in local market time.

Defining them in London / New York local time means daylight saving changes
are handled automatically, including the weeks where the US and UK switch
on different dates.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .timeutil import LONDON, NEW_YORK, UTC


@dataclass(frozen=True)
class Window:
    name: str
    tz: object
    start: time
    end: time  # exclusive

    def bounds_utc(self, day: date) -> tuple[datetime, datetime]:
        start = datetime.combine(day, self.start, tzinfo=self.tz).astimezone(UTC)
        end = datetime.combine(day, self.end, tzinfo=self.tz).astimezone(UTC)
        return start, end

    def contains(self, ts_utc: datetime) -> bool:
        local = ts_utc.astimezone(self.tz)
        return self.start <= local.time() < self.end


# Entry windows (spec v1, "Overview and scope")
LONDON_ENTRY = Window("london_entry", LONDON, time(7, 0), time(11, 0))
NY_ENTRY = Window("ny_entry", NEW_YORK, time(8, 30), time(11, 30))

# Idea 1 (H1 structure): one long entry window per day, London open to about
# noon New York.
DAY_ENTRY = Window("day_entry", LONDON, time(7, 0), time(17, 0))

# Liquidity ranges (spec v1, "Definitions")
ASIAN_RANGE = Window("asian_range", LONDON, time(0, 0), time(6, 0))
LONDON_RANGE = Window("london_range", LONDON, time(7, 0), time(12, 0))

# Time exit (spec v1): close open positions at 16:00 New York
NY_TIME_EXIT = time(16, 0)


def entry_session(ts_utc: datetime) -> str | None:
    """Which entry session a UTC timestamp falls in, if any."""
    if ts_utc.tzinfo is None:
        raise ValueError("ts_utc must be timezone-aware")
    if ts_utc.astimezone(NEW_YORK).weekday() >= 5:
        return None
    if LONDON_ENTRY.contains(ts_utc):
        return "london"
    if NY_ENTRY.contains(ts_utc):
        return "new_york"
    return None


def time_exit_utc(day: date) -> datetime:
    return datetime.combine(day, NY_TIME_EXIT, tzinfo=NEW_YORK).astimezone(UTC)


def trading_day(ts_utc: datetime) -> date:
    """FX trading day: rolls over at 17:00 New York time."""
    ny = ts_utc.astimezone(NEW_YORK)
    return (ny + timedelta(hours=7)).date()
