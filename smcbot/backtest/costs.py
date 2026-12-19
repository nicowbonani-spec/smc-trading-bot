"""Trading costs per instrument, in price units per 1 unit of the instrument.

Commission: a typical raw-spread account charges about $3.50 per lot per
side. One FX lot is 100,000 units, one gold lot is 100 oz.
For USDxxx pairs the commission is paid in USD on 100,000 USD, so in quote
currency it is 3.5 / 100,000 x price; we use a high price of the 2019-2023
range (USDJPY 150, USDCAD 1.45, USDCHF 1.02) to stay on the safe side.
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
    "USDJPY": Costs(0.001, 3.5 / 100_000 * 150, 0.5 * TYPICAL_SPREAD["USDJPY"]),
    "AUDUSD": Costs(0.00001, 3.5 / 100_000, 0.5 * TYPICAL_SPREAD["AUDUSD"]),
    "USDCAD": Costs(0.00001, 3.5 / 100_000 * 1.45, 0.5 * TYPICAL_SPREAD["USDCAD"]),
    "USDCHF": Costs(0.00001, 3.5 / 100_000 * 1.02, 0.5 * TYPICAL_SPREAD["USDCHF"]),
}
