"""Trading costs per instrument, in price units per 1 unit of the instrument.

Commission: a typical raw-spread account charges about $3.50 per lot per
side. One FX lot is 100,000 units, one gold lot is 100 oz.
Slippage: 0.5x the typical spread on stop and time exits (spec v1). Limit
entries and limit targets get no slippage, but only fill when price trades
through them by one tick.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..data.histdata import TYPICAL_SPREAD


@dataclass(frozen=True)
class Costs:
    tick: float
    commission_per_side: float
    slippage: float

    def scaled(self, mult: float) -> "Costs":
        return Costs(self.tick, self.commission_per_side * mult, self.slippage * mult)


COSTS = {
    "EURUSD": Costs(0.00001, 3.5 / 100_000, 0.5 * TYPICAL_SPREAD["EURUSD"]),
    "GBPUSD": Costs(0.00001, 3.5 / 100_000, 0.5 * TYPICAL_SPREAD["GBPUSD"]),
    "XAUUSD": Costs(0.01, 3.5 / 100, 0.5 * TYPICAL_SPREAD["XAUUSD"]),
}
