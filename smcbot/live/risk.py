"""Risk manager: the gatekeeper. Every order needs its approval.

Same rules as the backtest portfolio step (spec v1): 0.5% risk per trade,
EURUSD and GBPUSD count as one position, total open risk <= 2%, no new
trades after 2 losses or -1.5% on the trading day. Live it also stops
everything when the kill switch is on.

One difference to the backtest, on purpose: the backtest checks the rules at
the fill, live has to decide when the order is placed. So a pending order
already counts as open risk. That can only make live stricter, never looser.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from ..backtest.engine import RiskConfig
from ..data import instruments
from ..sessions import trading_day
from ..strategy.detector import Setup


@dataclass
class Position:
    setup_id: str
    symbol: str
    group: str
    risk_pct: float
    until: pd.Timestamp          # exit time, or expiry if never filled


@dataclass
class RiskState:
    open: list[Position] = field(default_factory=list)
    day_losses: dict[date, int] = field(default_factory=dict)
    day_pnl_pct: dict[date, float] = field(default_factory=dict)
    equity_pct: float = 100.0
    peak_pct: float = 100.0

    def close(self, pos: Position, r: float | None, day: date):
        self.open = [p for p in self.open if p.setup_id != pos.setup_id]
        if r is None:          # never filled
            return
        pnl = pos.risk_pct * r
        self.day_pnl_pct[day] = self.day_pnl_pct.get(day, 0.0) + pnl
        if r < 0:
            self.day_losses[day] = self.day_losses.get(day, 0) + 1
        self.equity_pct *= 1 + pnl / 100
        self.peak_pct = max(self.peak_pct, self.equity_pct)

    @property
    def drawdown_pct(self) -> float:
        return (self.peak_pct - self.equity_pct) / self.peak_pct * 100


class RiskManager:
    def __init__(self, config: RiskConfig = RiskConfig(), max_spread_share: float = 0.2):
        self.cfg, self.max_spread_share = config, max_spread_share

    def check(self, s: Setup, state: RiskState, kill_switch: bool = False,
              live_spread: float | None = None) -> str | None:
        """None = approved, else the reason for the veto."""
        if kill_switch:
            return "kill_switch"
        group = instruments.get(s.symbol).risk_group
        day = trading_day(s.order_time.to_pydatetime())
        if any(p.symbol == s.symbol for p in state.open):
            return "position_open"
        if any(p.group == group for p in state.open):
            return "same_risk_group_open"
        if sum(p.risk_pct for p in state.open) + self.cfg.risk_pct > self.cfg.max_open_risk_pct:
            return "max_open_risk"
        if state.day_losses.get(day, 0) >= self.cfg.daily_max_losses:
            return "daily_loss_count"
        if state.day_pnl_pct.get(day, 0.0) <= -self.cfg.daily_max_loss_pct:
            return "daily_loss_pct"
        if live_spread is not None and s.risk and live_spread > self.max_spread_share * s.risk:
            return "spread_too_wide"
        return None
