"""Paper executor: the bot's own simulated account.

Orders are filled with exactly the backtest fill model (smcbot/backtest/
fills.py): limit only on a trade-through, stop first, real bid/ask from the
feed, commission and slippage. Each update re-runs the model on all bars
known so far, so an order's outcome can only depend on the past.

Any executor has the same three methods (place, cancel_pending, update), so
an MT5 demo executor can replace this one later without touching the rest.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from ..backtest.costs import COSTS
from ..backtest.fills import Bars, Result, simulate
from ..strategy.config import BASELINE, StrategyConfig
from ..strategy.detector import Setup


@dataclass
class Order:
    sid: str
    setup: Setup
    risk_pct: float
    filled: bool = False


@dataclass
class Update:
    sid: str
    kind: str            # filled | closed | not_filled
    result: Result


class PaperExecutor:
    name = "paper"

    def __init__(self, config: StrategyConfig = BASELINE, cost_mult: float = 1.0,
                 news: list[pd.Timestamp] | None = None):
        self.cfg, self.cost_mult = config, cost_mult
        w = pd.Timedelta(minutes=config.news_window_minutes)
        self.news_w = [(e - w, e + w) for e in (news or [])]
        self.orders: dict[str, Order] = {}

    def place(self, sid: str, s: Setup, risk_pct: float, filled: bool = False):
        self.orders[sid] = Order(sid, s, risk_pct, filled)

    def cancel_pending(self) -> list[str]:
        gone = [k for k, o in self.orders.items() if not o.filled]
        for k in gone:
            del self.orders[k]
        return gone

    def update(self, m1: dict[str, pd.DataFrame]) -> list[Update]:
        out = []
        bars_cache: dict[str, Bars] = {}
        for sid, o in list(self.orders.items()):
            s = o.setup
            if s.symbol not in bars_cache:
                bars_cache[s.symbol] = Bars(m1[s.symbol])
            res = simulate(bars_cache[s.symbol], s.side, s.entry, s.sl, s.tp1, s.tp2, s.order_time, s.expiry,
                           s.extreme, COSTS[s.symbol].scaled(self.cost_mult), self.cfg.exit_style,
                           self.cfg.fixed_rr, self.news_w)
            if res.status == "no_data":
                continue                                    # still waiting for a fill
            if res.status != "filled":
                del self.orders[sid]
                out.append(Update(sid, "not_filled", res))
                continue
            if res.exit_reason == "end_of_data":            # open position
                if not o.filled:
                    o.filled = True
                    out.append(Update(sid, "filled", res))
                continue
            del self.orders[sid]
            if not o.filled:
                out.append(Update(sid, "filled", res))
            out.append(Update(sid, "closed", res))
        return out
