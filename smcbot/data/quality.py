"""Data quality checks for gate 1 of the roadmap.

1. Gaps: minutes missing while the market should be open.
2. Time zone alignment: on US jobs report (NFP) days, the biggest one-minute
   move in EURUSD should start at 08:30 New York time. If the data were
   shifted by an hour or more, it would show up here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import pandas as pd

from ..timeutil import NEW_YORK, UTC
from .calendar import us_holidays

# FX and gold trade from Sunday 17:00 to Friday 17:00 New York time.
# Gold also stops daily from 17:00 to 18:00 New York time.
WEEK_OPEN = time(17, 0)
GOLD_BREAK = (time(17, 0), time(18, 0))


def market_should_be_open(ts_utc: pd.Timestamp, symbol: str) -> bool:
    ny = ts_utc.tz_convert(NEW_YORK)
    wd, t = ny.weekday(), ny.time()
    if wd == 5:
        return False
    if wd == 6 and t < WEEK_OPEN:
        return False
    if wd == 4 and t >= WEEK_OPEN:
        return False
    if (ny.month, ny.day) in {(12, 25), (1, 1)}:
        return False
    if symbol == "XAUUSD" and GOLD_BREAK[0] <= t < GOLD_BREAK[1]:
        return False
    # Thin holiday sessions (24 Dec, 31 Dec) are allowed to have gaps.
    if (ny.month, ny.day) in {(12, 24), (12, 31), (12, 26)}:
        return False
    return True


def open_mask(index: pd.DatetimeIndex, symbol: str):
    """Vectorised market_should_be_open for a whole index."""
    ny = index.tz_convert(NEW_YORK)
    wd = ny.weekday
    mins = ny.hour * 60 + ny.minute
    week_open = WEEK_OPEN.hour * 60
    holiday = pd.Index(ny.month * 100 + ny.day).isin([1225, 101, 1224, 1231, 1226])
    years = range(int(ny.year.min()), int(ny.year.max()) + 1) if len(ny) else []
    hol_days = {d for y in years for d in us_holidays(y)}
    # Use the FX trading day (rolls at 17:00 New York), so the Sunday or
    # evening session that opens a holiday counts as part of that holiday.
    day = pd.Index((ny + pd.Timedelta(hours=7)).date)
    holiday = holiday | day.isin(list(hol_days))
    mask = ~((wd == 5) | ((wd == 6) & (mins < week_open)) | ((wd == 4) & (mins >= week_open)) | holiday)
    if symbol == "XAUUSD":
        b0 = GOLD_BREAK[0].hour * 60 + GOLD_BREAK[0].minute
        b1 = GOLD_BREAK[1].hour * 60 + GOLD_BREAK[1].minute
        mask &= ~((mins >= b0) & (mins < b1))
    return mask


@dataclass
class GapReport:
    symbol: str
    expected_minutes: int
    missing_minutes: int
    long_gaps: list[tuple[pd.Timestamp, int]] = field(default_factory=list)  # (start, minutes)

    @property
    def coverage(self) -> float:
        return 1 - self.missing_minutes / self.expected_minutes if self.expected_minutes else 0.0

    def big_gaps(self, max_gap_minutes: int = 60) -> list[tuple[pd.Timestamp, int]]:
        return [g for g in self.long_gaps if g[1] > max_gap_minutes]

    def passed(self, min_coverage: float = 0.98, max_big_gaps: int = 3) -> bool:
        """Clean: high coverage and only a few isolated outages."""
        return self.coverage >= min_coverage and len(self.big_gaps()) <= max_big_gaps

    def usable_with_mask(self, min_coverage: float = 0.85) -> bool:
        """Holey but usable if the backtest skips sessions that touch a gap."""
        return self.coverage >= min_coverage


def gap_report(m1: pd.DataFrame, symbol: str, long_gap_minutes: int = 15) -> GapReport:
    if m1.empty:
        return GapReport(symbol, 0, 0)
    full = pd.date_range(m1.index.min().floor("1min"), m1.index.max(), freq="1min", tz="UTC")
    expected = full[open_mask(full, symbol)]
    present = m1.index.floor("1min")
    missing = expected.difference(present)
    gaps: list[tuple[pd.Timestamp, int]] = []
    if len(missing):
        run_start, prev, run = missing[0], missing[0], 1
        for ts in missing[1:]:
            if ts - prev == pd.Timedelta(minutes=1):
                run += 1
            else:
                if run >= long_gap_minutes:
                    gaps.append((run_start, run))
                run_start, run = ts, 1
            prev = ts
        if run >= long_gap_minutes:
            gaps.append((run_start, run))
    return GapReport(symbol, len(expected), len(missing), gaps)


def first_fridays(start: date, end: date) -> list[date]:
    """First Friday of each month: the usual NFP release day."""
    out = []
    d = date(start.year, start.month, 1)
    while d <= end:
        f = d + timedelta(days=(4 - d.weekday()) % 7)
        if start <= f <= end:
            out.append(f)
        d = date(d.year + (d.month // 12), d.month % 12 + 1, 1)
    return out


@dataclass
class AlignmentReport:
    days_checked: int
    days_at_0830: int
    misses: list[tuple[date, str]]

    @property
    def hit_rate(self) -> float:
        return self.days_at_0830 / self.days_checked if self.days_checked else 0.0

    def passed(self, min_hit_rate: float = 0.6) -> bool:
        # NFP is sometimes moved (holidays, shutdowns), so not every first
        # Friday is a release. A shifted dataset would score near zero.
        return self.days_checked >= 6 and self.hit_rate >= min_hit_rate


def nfp_alignment(m1: pd.DataFrame, start: date, end: date) -> AlignmentReport:
    """Check that the biggest EURUSD minute on NFP days starts at 08:30 New York."""
    rng = (m1["high_bid"] - m1["low_bid"]) if "high_bid" in m1 else (m1["high"] - m1["low"])
    checked = hits = 0
    misses = []
    for day in first_fridays(start, end):
        lo = datetime.combine(day, time(6, 0), tzinfo=NEW_YORK).astimezone(UTC)
        hi = datetime.combine(day, time(12, 0), tzinfo=NEW_YORK).astimezone(UTC)
        window = rng[(rng.index >= lo) & (rng.index < hi)]
        if len(window) < 200:
            continue
        checked += 1
        peak = window.idxmax().tz_convert(NEW_YORK)
        if peak.hour == 8 and 30 <= peak.minute <= 31:
            hits += 1
        else:
            misses.append((day, peak.strftime("%H:%M")))
    return AlignmentReport(checked, hits, misses)


def gap_periods(m1: pd.DataFrame, symbol: str, min_minutes: int = 5) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Missing stretches (start, end) while the market should be open.

    The backtest refuses any setup whose lifetime overlaps one of these, so a
    data hole can never create or hide a trade.
    """
    rep = gap_report(m1, symbol, long_gap_minutes=min_minutes)
    return [(start, start + pd.Timedelta(minutes=mins)) for start, mins in rep.long_gaps]
