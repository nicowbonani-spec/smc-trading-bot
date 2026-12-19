"""Run the strategy over history: setups per instrument, then portfolio risk rules."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..data import instruments
from ..data.candles import resample
from ..data.quality import gap_periods
from ..sessions import trading_day
from ..strategy.config import BASELINE, StrategyConfig
from ..strategy.detector import detect
from .costs import COSTS
from .fills import Bars, simulate


@dataclass(frozen=True)
class RiskConfig:
    risk_pct: float = 0.5          # per trade
    max_open_risk_pct: float = 2.0
    daily_max_losses: int = 2
    daily_max_loss_pct: float = 1.5
    pause_drawdown_pct: float = 7.0
    cost_mult: float = 1.0


def _overlaps(a0, a1, gaps) -> bool:
    return any(g0 < a1 and g1 > a0 for g0, g1 in gaps)


def run_instrument(symbol: str, m1: pd.DataFrame, config: StrategyConfig = BASELINE,
                   news: list[pd.Timestamp] | None = None, cost_mult: float = 1.0,
                   start=None, end=None) -> pd.DataFrame:
    """All setups for one instrument with their simulated outcome (before portfolio rules)."""
    m15 = resample(m1, config.structure_tf)
    setups = detect(symbol, m15, config, news, start, end)
    bars = Bars(m1)
    gaps = gap_periods(m1, symbol)
    costs = COSTS[symbol].scaled(cost_mult)
    w = pd.Timedelta(minutes=config.news_window_minutes)
    news_w = [(e - w, e + w) for e in (news or [])]
    rows = []
    busy_until = None
    for s in sorted(setups, key=lambda x: x.order_time):
        row = s.to_dict()
        row.update(status=s.skip_reason and "skipped", fill_time=None, exit_time=None, exit_reason=None,
                   r=np.nan, r_gross=np.nan, tp1_hit=False)
        if s.skip_reason is None:
            if busy_until is not None and s.order_time < busy_until:
                row["status"], row["skip_reason"] = "skipped", "position_open"
            else:
                res = simulate(bars, s.side, s.entry, s.sl, s.tp1, s.tp2, s.order_time, s.expiry, s.extreme,
                               costs, config.exit_style, config.fixed_rr, news_w)
                row.update(status=res.status, fill_time=res.fill_time, exit_time=res.exit_time,
                           exit_reason=res.exit_reason, r=res.r, r_gross=res.r_gross, tp1_hit=res.tp1_hit)
                stop = res.exit_time if res.exit_time is not None else s.expiry
                if res.status == "filled":
                    busy_until = res.exit_time
                if _overlaps(s.breach_time, stop, gaps):
                    row["status"], row["skip_reason"] = "excluded", "data_gap"
        rows.append(row)
    df = pd.DataFrame(rows)
    if not df.empty:
        df["year"] = pd.to_datetime(df["order_time"]).dt.year
    return df


def apply_portfolio(trades: pd.DataFrame, risk: RiskConfig = RiskConfig()) -> pd.DataFrame:
    """Apply the risk manager to filled trades of all instruments, in fill order.

    Rules (spec v1): EURUSD and GBPUSD count as one position, total open risk
    <= 2%, no new trades after 2 losses or -1.5% (closed) on the trading day.
    The -7% pause is counted but does not stop the backtest, so the whole
    period is still measured.
    """
    filled = trades[trades["status"] == "filled"].copy().sort_values("fill_time")
    filled["taken"] = False
    filled["veto"] = None
    open_pos: list[tuple[pd.Timestamp, str, float]] = []   # (exit_time, group, risk%)
    day_losses: dict = {}
    day_pnl: dict = {}
    closed: list[tuple[pd.Timestamp, object, float]] = []
    equity, peak, max_dd, pauses, paused = 100.0, 100.0, 0.0, 0, False
    curve = []
    for idx, t in filled.iterrows():
        now = t["fill_time"]
        # settle trades closed before now
        still = []
        for ex, grp, rk, r, day in open_pos:
            if ex <= now:
                pnl = equity * rk / 100 * r
                equity += pnl
                day_pnl[day] = day_pnl.get(day, 0.0) + rk * r
                if r < 0:
                    day_losses[day] = day_losses.get(day, 0) + 1
                peak = max(peak, equity)
                dd = (peak - equity) / peak * 100
                max_dd = max(max_dd, dd)
                if dd >= risk.pause_drawdown_pct and not paused:
                    pauses += 1
                    paused = True
                if dd < risk.pause_drawdown_pct:
                    paused = False
                curve.append((ex, equity))
            else:
                still.append((ex, grp, rk, r, day))
        open_pos = still
        group = instruments.get(t["symbol"]).risk_group
        day = trading_day(now.to_pydatetime())
        veto = None
        if any(g == group for _, g, *_ in open_pos):
            veto = "same_risk_group_open"
        elif sum(rk for _, _, rk, *_ in open_pos) + risk.risk_pct > risk.max_open_risk_pct:
            veto = "max_open_risk"
        elif day_losses.get(day, 0) >= risk.daily_max_losses:
            veto = "daily_loss_count"
        elif day_pnl.get(day, 0.0) <= -risk.daily_max_loss_pct:
            veto = "daily_loss_pct"
        if veto:
            filled.at[idx, "veto"] = veto
            continue
        filled.at[idx, "taken"] = True
        open_pos.append((t["exit_time"], group, risk.risk_pct, t["r"], day))
    for ex, grp, rk, r, day in sorted(open_pos, key=lambda x: x[0]):
        equity += equity * rk / 100 * r
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak * 100)
        curve.append((ex, equity))
    filled.attrs.update(final_equity=equity, max_dd_pct=max_dd, pauses=pauses,
                        curve=sorted(curve, key=lambda x: x[0]))
    return filled
