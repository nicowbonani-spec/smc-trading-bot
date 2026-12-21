"""Replay: drive the live pipeline with old data, candle by candle.

Scanner -> Rater -> Risk manager -> paper executor, in the same order and
with the same code as on the demo account. The paper executor uses the
backtest fill model, and a trade's result only enters the journal once the
replay clock has passed its exit. No broker is needed.

Gate for step 1: the replay must find exactly the setups the batch backtest
finds for the same period (see compare_with_backtest).
"""
from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..backtest.costs import COSTS
from ..backtest.engine import RiskConfig, _overlaps
from ..backtest.fills import Bars, simulate
from ..data import instruments
from ..data.candles import resample
from ..data.quality import gap_periods
from ..sessions import trading_day
from ..strategy.config import BASELINE, StrategyConfig
from ..strategy.detector import Setup, detect
from .db import DB
from .rater import grade
from .risk import Position, RiskManager, RiskState
from .scanner import Scanner, config_version, is_scan_time, setup_id

M15 = pd.Timedelta(minutes=15)


@dataclass
class _Pending:
    until: pd.Timestamp
    pos: Position
    trade: dict
    r: float | None


def setup_row(s: Setup, mode: str, cfg: StrategyConfig) -> dict:
    g, pts = grade(s)
    d = s.to_dict()
    return dict(id=setup_id(s), mode=mode, strategy=cfg.name, version=config_version(cfg), symbol=s.symbol,
                session=s.session, side=s.side, order_time=s.order_time, expiry=s.expiry, entry=s.entry, sl=s.sl,
                tp1=s.tp1, tp2=s.tp2, rr1=s.rr1, skip_reason=s.skip_reason, grade=g,
                grade_points=json.dumps(pts), decision=None, veto=None, risk_pct=None,
                data=json.dumps(d, default=str))


def run_replay(db: DB, m1: dict[str, pd.DataFrame], start: str, end: str, config: StrategyConfig = BASELINE,
               risk: RiskConfig = RiskConfig(), news: list[pd.Timestamp] | None = None,
               mode: str = "replay", progress=None) -> dict:
    """m1: symbol -> M1 frame (with a few weeks of warm-up before `start`)."""
    t0, t1 = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC")
    db.clear_mode(mode)
    db.set(f"{mode}_period", f"{start} bis {end}")
    db.set(f"{mode}_strategy", config_version(config))
    scanner, rm, state = Scanner(config, news), RiskManager(risk), RiskState()
    m15 = {s: resample(df, config.structure_tf) for s, df in m1.items()}
    bars = {s: Bars(df) for s, df in m1.items()}
    gaps = {s: gap_periods(df, s) for s, df in m1.items()}
    w = pd.Timedelta(minutes=config.news_window_minutes)
    news_w = [(e - w, e + w) for e in (news or [])]

    # every M15 close in an entry window, all symbols, in time order
    clock = []
    for sym, df in m15.items():
        closes = df.index[(df.index >= t0 - M15) & (df.index < t1)] + M15
        clock += [(t, sym) for t in closes if is_scan_time(t, config)]
    clock.sort()

    pending: list[tuple] = []
    counts = dict(scans=0, setups=0, approved=0, vetoed=0, skipped=0)
    last_day = None

    def settle(now):
        while pending and pending[0][0] <= now:
            _, _, p = heapq.heappop(pending)
            day = trading_day(p.pos.until.to_pydatetime())
            state.close(p.pos, p.r, day)
            db.save_trade(p.trade, commit=False)
            msg = (f"{p.trade['symbol']} {p.trade['status']}" + (" (Datenlücke, zählt nicht)"
                   if p.trade["status"] == "excluded" else "") if p.r is None else
                   f"{p.trade['symbol']} geschlossen: {p.r:+.2f}R ({p.trade['exit_reason']})")
            db.event(p.until, mode, "executor", "trade_closed", msg, {"setup_id": p.trade["setup_id"]}, commit=False)

    for n, (t, sym) in enumerate(clock):
        settle(t)
        day = trading_day(t.to_pydatetime())
        if day != last_day:
            for bot in ("feed", "scanner", "rater", "risk", "executor", "tracker"):
                db.heartbeat(bot, mode, "ok", t, commit=False)
            last_day = day
            db.commit()
            if progress:
                progress(n, len(clock), t)
        counts["scans"] += 1
        for s in scanner.on_close(sym, m15[sym], t):
            counts["setups"] += 1
            row = setup_row(s, mode, config)
            sid = row["id"]
            if db.has_setup(sid, mode, config.name):
                continue
            db.event(t, mode, "scanner", "setup", f"{sym} {s.session} {'Long' if s.side == 1 else 'Short'} "
                     f"Entry {s.entry:.5g} Stop {s.sl:.5g}", {"setup_id": sid}, commit=False)
            db.event(t, mode, "rater", "grade", f"{sym}: Note {row['grade']} (nur Aufzeichnung)",
                     {"setup_id": sid}, commit=False)
            if s.skip_reason:
                row["decision"] = "skipped"
                counts["skipped"] += 1
                db.save_setup(row, commit=False)
                continue
            veto = rm.check(s, state, kill_switch=db.kill_switch_on())
            if veto:
                row.update(decision="vetoed", veto=veto)
                counts["vetoed"] += 1
                db.save_setup(row, commit=False)
                db.event(t, mode, "risk", "veto", f"{sym}: abgelehnt ({veto})", {"setup_id": sid}, commit=False)
                continue
            row.update(decision="approved", risk_pct=risk.risk_pct)
            counts["approved"] += 1
            db.save_setup(row, commit=False)
            db.event(t, mode, "risk", "approved", f"{sym}: freigegeben, Risiko {risk.risk_pct}%",
                     {"setup_id": sid}, commit=False)
            res = simulate(bars[sym], s.side, s.entry, s.sl, s.tp1, s.tp2, s.order_time, s.expiry, s.extreme,
                           COSTS[sym].scaled(risk.cost_mult), config.exit_style, config.fixed_rr, news_w)
            filled = res.status == "filled"
            until = res.exit_time if filled and res.exit_time is not None else s.expiry
            r = float(res.r) if filled else None
            status = "closed" if filled else res.status
            if _overlaps(s.breach_time, until, gaps[sym]):
                # same rule as the backtest: a data hole during the setup's life voids the result,
                # but a filled trade still holds its place until its exit
                status, r = "excluded", None
            trade = dict(setup_id=sid, mode=mode, strategy=config.name, symbol=sym, side=s.side,
                         status=status, fill_time=res.fill_time,
                         exit_time=res.exit_time, exit_reason=res.exit_reason,
                         r=r, risk_pct=risk.risk_pct, pnl_pct=None if r is None else r * risk.risk_pct)
            pos = Position(sid, sym, instruments.get(sym).risk_group, risk.risk_pct, pd.Timestamp(until))
            heapq.heappush(pending, (pos.until, sid, _Pending(pos.until, pos, trade, r)))
            db.event(t, mode, "executor", "order", f"{sym}: Limit-Order platziert (Papier)", {"setup_id": sid},
                     commit=False)
    settle(pd.Timestamp.max.tz_localize("UTC"))
    db.commit()
    counts.update(equity_pct=round(state.equity_pct, 2), max_open=None)
    db.event(t1, mode, "tracker", "replay_done", f"Replay fertig: {counts['setups']} Setups, "
             f"{counts['approved']} freigegeben", counts)
    return counts


def _key(s) -> tuple:
    get = (lambda k: s[k]) if isinstance(s, dict) else (lambda k: getattr(s, k))
    tp1 = get("tp1")
    return (get("symbol"), pd.Timestamp(get("order_time")).isoformat(), int(get("side")),
            round(float(get("entry")), 6), round(float(get("sl")), 6),
            None if tp1 is None or (isinstance(tp1, float) and math.isnan(tp1)) else round(float(tp1), 6),
            get("skip_reason"))


def compare_with_backtest(db: DB, m1: dict[str, pd.DataFrame], start: str, end: str,
                          config: StrategyConfig = BASELINE, news=None, mode: str = "replay") -> dict:
    """Setups of the batch backtest vs setups the replay recorded, same period."""
    t0, t1 = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC")
    batch = set()
    for sym, df in m1.items():
        m15 = resample(df, config.structure_tf)
        for s in detect(sym, m15, config, news):
            if t0 <= s.order_time < t1:
                batch.add(_key(s))
    live = set()
    for r in db.rows("SELECT data FROM setups WHERE mode=? AND strategy=?", (mode, config.name)):
        d = json.loads(r["data"])
        if t0 <= pd.Timestamp(d["order_time"]) < t1:
            live.add(_key(d))
    both = batch & live
    return dict(batch=len(batch), replay=len(live), both=len(both),
                only_batch=sorted(batch - live), only_replay=sorted(live - batch),
                match=(len(both) / len(batch | live)) if (batch | live) else 1.0)
