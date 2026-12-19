"""Instrument settings shared by every part of the system."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Instrument:
    symbol: str            # our name, also the usual MT5 name
    dukascopy: str         # Dukascopy datafeed name
    price_scale: int       # Dukascopy stores price * scale as an integer
    pip: float             # one pip / point used for reporting
    risk_group: str        # instruments in the same group count as one position


INSTRUMENTS: dict[str, Instrument] = {
    "XAUUSD": Instrument("XAUUSD", "XAUUSD", 1_000, 0.01, "gold"),
    "EURUSD": Instrument("EURUSD", "EURUSD", 100_000, 0.0001, "usd_fx"),
    "GBPUSD": Instrument("GBPUSD", "GBPUSD", 100_000, 0.0001, "usd_fx"),
    # Spec v2 fresh-data pairs (chosen 19 Dec 2026 before any of their data was
    # tested). USDCHF moves almost exactly against EURUSD, so it shares the
    # usd_fx group; the others get their own group.
    "USDJPY": Instrument("USDJPY", "USDJPY", 1_000, 0.01, "jpy"),
    "AUDUSD": Instrument("AUDUSD", "AUDUSD", 100_000, 0.0001, "aud"),
    "USDCAD": Instrument("USDCAD", "USDCAD", 100_000, 0.0001, "cad"),
    "USDCHF": Instrument("USDCHF", "USDCHF", 100_000, 0.0001, "usd_fx"),
}


def get(symbol: str) -> Instrument:
    try:
        return INSTRUMENTS[symbol.upper()]
    except KeyError:
        raise KeyError(f"unknown instrument {symbol!r}; known: {sorted(INSTRUMENTS)}") from None
