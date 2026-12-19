"""High-impact news times for the news filter (spec v1: +-15 minutes).

A full calendar (CPI, FOMC, ECB, BoE ...) is read from data/news/events.csv
with a column time_utc, if that file exists. Without it only the US jobs
report is known: first Friday of the month, 08:30 New York. That is an
approximation and is reported as such.
"""
from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from ..timeutil import NEW_YORK, UTC
from .quality import first_fridays


def nfp_times(start: date, end: date) -> list[pd.Timestamp]:
    return [pd.Timestamp(datetime.combine(d, time(8, 30), tzinfo=NEW_YORK).astimezone(UTC)) for d in first_fridays(start, end)]


def load_events(start: date, end: date, path: Path = Path("data/news/events.csv")) -> tuple[list[pd.Timestamp], str]:
    if path.exists():
        df = pd.read_csv(path)
        ts = pd.to_datetime(df["time_utc"], utc=True)
        ts = ts[(ts.dt.date >= start) & (ts.dt.date <= end)]
        return sorted(ts.tolist()), f"calendar file {path} ({len(ts)} events)"
    return nfp_times(start, end), "jobs report only (first Friday 08:30 New York); no calendar file"


def windows(events: list[pd.Timestamp], minutes: int = 15) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    w = pd.Timedelta(minutes=minutes)
    return [(e - w, e + w) for e in events]
