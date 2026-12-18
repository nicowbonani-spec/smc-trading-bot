"""US market holidays that change FX and gold trading hours.

On these days CME gold (and thin FX liquidity providers) stop early,
usually at 13:00 New York time, and reopen at the normal 18:00 New York.
Good Friday closes gold for the whole day. Data feeds often show holes on
these days, so they are not counted as data errors, and the strategy
should not trade them.
"""
from __future__ import annotations

from datetime import date, timedelta


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year + (month // 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def good_friday(year: int) -> date:
    return easter(year) - timedelta(days=2)


def us_holidays(year: int) -> dict[date, str]:
    h = {
        _observed(date(year, 1, 1)): "New Year",
        _nth_weekday(year, 1, 0, 3): "Martin Luther King Day",
        _nth_weekday(year, 2, 0, 3): "Presidents Day",
        good_friday(year): "Good Friday",
        _last_weekday(year, 5, 0): "Memorial Day",
        _observed(date(year, 7, 4)): "Independence Day",
        _nth_weekday(year, 9, 0, 1): "Labor Day",
        _nth_weekday(year, 11, 3, 4): "Thanksgiving",
        _nth_weekday(year, 11, 3, 4) + timedelta(days=1): "Day after Thanksgiving (early close)",
        _observed(date(year, 12, 25)): "Christmas",
    }
    if year >= 2022:
        h[_observed(date(year, 6, 19))] = "Juneteenth"
    return h


def is_us_holiday(d: date) -> bool:
    return d in us_holidays(d.year)
