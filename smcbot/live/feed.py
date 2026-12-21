"""Price feeds for the live runner. A feed only delivers closed M1 bars.

MT5Feed reads a running MT5 terminal (any login, also a free MetaQuotes demo;
the bot never sends orders through it in paper mode). HistoricalFeed plays
stored bars with a movable clock, for tests and dry runs. Both return frames
in the backtest format: UTC open-time index, *_bid / *_ask columns, spread.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

MIN = pd.Timedelta(minutes=1)


class Feed:
    def now(self) -> pd.Timestamp:
        raise NotImplementedError

    def m1_since(self, symbol: str, since: pd.Timestamp) -> pd.DataFrame:
        """Closed M1 bars with open time >= since."""
        raise NotImplementedError

    def quote(self, symbol: str) -> tuple[float, float] | None:
        """Current (bid, ask), or None if the feed only has bars."""
        return None

    def describe(self) -> str:
        return type(self).__name__


class HistoricalFeed(Feed):
    def __init__(self, m1: dict[str, pd.DataFrame], start: pd.Timestamp):
        self.m1, self.clock = m1, pd.Timestamp(start)

    def now(self) -> pd.Timestamp:
        return self.clock

    def advance(self, delta=MIN):
        self.clock += delta

    def m1_since(self, symbol, since):
        df = self.m1[symbol]
        return df[(df.index >= since) & (df.index + MIN <= self.clock)]

    def describe(self):
        return "Historische Daten (Test)"


class MT5Feed(Feed):
    """Live bars from the MT5 terminal on this Windows computer."""

    def __init__(self, symbols: list[str], clock=None, check_clock: bool = True):
        import MetaTrader5 as mt5   # only on Windows

        from ..data.mt5_history import check_clock as _check, connect, resolve_symbol
        from ..timeutil import BrokerClock
        self.mt5, self.clock = mt5, clock or BrokerClock()
        connect(mt5)
        self.names = {s: resolve_symbol(mt5, s) for s in symbols}
        acc = mt5.account_info()
        self.server = acc.server if acc else "?"
        if check_clock:
            try:
                _check(mt5, [self.names[s] for s in symbols], self.clock)
                self.clock_note = "Broker-Uhr geprüft"
            except RuntimeError as e:
                if "no fresh tick" not in str(e):
                    raise                 # wrong broker clock: times would be shifted, never run like that
                self.clock_note = f"Broker-Uhr nicht geprüft (Markt zu): {e}"

    def now(self):
        return pd.Timestamp(datetime.now(timezone.utc))

    def m1_since(self, symbol, since):
        from ..data.mt5_history import download_m1
        now = self.now()
        df = download_m1(self.mt5, self.names[symbol], since.to_pydatetime(), (now + MIN).to_pydatetime(),
                         self.clock, chunk_days=40)
        if df.empty:
            return df
        return df[(df.index >= since) & (df.index + MIN <= now)]

    def quote(self, symbol):
        tick = self.mt5.symbol_info_tick(self.names[symbol])
        return (tick.bid, tick.ask) if tick and tick.bid > 0 and tick.ask >= tick.bid else None

    def describe(self):
        return f"MT5 ({self.server})"
