"""Live runner: one loop that drives feed -> scanner -> rater -> risk -> executor.

Call step() every few seconds. Each step fetches new closed M1 bars, scans
every M15 candle that has closed since the last step, lets the risk manager
decide, places approved orders with the executor and books what the
executor reports. Everything goes into the journal. After a restart, open
orders and the account state are rebuilt from the journal first, so nothing
is placed twice and nothing is lost.
"""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd

from ..backtest.engine import RiskConfig
from ..data import instruments
from ..data.candles import resample
from ..sessions import trading_day
from ..strategy.config import BASELINE, StrategyConfig
from ..strategy.detector import Setup
from ..timeutil import NEW_YORK
from .db import DB
from .paper import PaperExecutor
from .replay import setup_row
from .risk import Position, RiskManager, RiskState
from .scanner import Scanner, config_version, is_scan_time

M1 = pd.Timedelta(minutes=1)
M15 = pd.Timedelta(minutes=15)
FAR = pd.Timestamp("2100-01-01", tz="UTC")
STALE_AFTER = pd.Timedelta(minutes=5)
LATE_AFTER = pd.Timedelta(minutes=5)      # a setup found later than this after its candle is not traded
BOTS = ("feed", "scanner", "rater", "risk", "executor", "tracker")


def market_open(now: pd.Timestamp) -> bool:
    """FX and gold trade from Sunday 17:00 to Friday 17:00 New York time, with a
    daily pause around 17:00-18:00 New York (gold stops for about an hour)."""
    ny = now.tz_convert(NEW_YORK)
    wd, h = ny.weekday(), ny.hour
    if h == 17:
        return False
    return not (wd == 5 or (wd == 4 and h >= 17) or (wd == 6 and h < 18))


def setup_from_dict(d: dict) -> Setup:
    fields = Setup.__dataclass_fields__
    kw = {k: d[k] for k in fields if k in d}
    for k in ("breach_time", "sweep_time", "bos_time", "order_time", "expiry"):
        kw[k] = pd.Timestamp(kw[k])
    kw["day"] = date.fromisoformat(str(kw["day"])[:10])
    for k in ("tp1", "tp2", "bos_swing"):
        v = kw.get(k)
        kw[k] = None if v is None or (isinstance(v, float) and np.isnan(v)) else float(v)
    return Setup(**kw)


class LiveRunner:
    def __init__(self, db: DB, feed, symbols: list[str], config: StrategyConfig = BASELINE,
                 risk: RiskConfig = RiskConfig(), news: list[pd.Timestamp] | None = None,
                 mode: str = "paper", executor=None, history_days: int = 30):
        self.db, self.feed, self.symbols, self.cfg, self.risk = db, feed, symbols, config, risk
        self.mode, self.history = mode, pd.Timedelta(days=history_days)
        self.scanner, self.rm = Scanner(config, news), RiskManager(risk)
        self.executor = executor or PaperExecutor(config, risk.cost_mult, news)
        self.m1: dict[str, pd.DataFrame] = {}
        self.last_scan: dict[str, pd.Timestamp] = {}
        self.state = RiskState()
        self._stale = False

    # -- start / restart --------------------------------------------------
    def start(self):
        now = self.feed.now()
        for s in self.symbols:
            self.m1[s] = self.feed.m1_since(s, now - self.history)
            self.last_scan[s] = now.floor("15min")       # never scan candles from before the start
        self._restore()
        self.db.set(f"{self.mode}_strategy", config_version(self.cfg))
        self.db.set(f"{self.mode}_period", f"seit {now:%d.%m.%Y %H:%M} UTC, Kurse: {self.feed.describe()}")
        self.db.event(now, self.mode, "tracker", "start",
                      f"Gestartet: {', '.join(self.symbols)}, {len(self.executor.orders)} offene Orders übernommen")

    def _restore(self):
        closed = self.db.rows("SELECT * FROM trades WHERE mode=? AND strategy=? AND r IS NOT NULL ORDER BY exit_time",
                              (self.mode, self.cfg.name))
        for t in closed:
            day = trading_day(pd.Timestamp(t["exit_time"]).to_pydatetime())
            pos = Position(t["setup_id"], t["symbol"], instruments.get(t["symbol"]).risk_group, t["risk_pct"], FAR)
            self.state.close(pos, t["r"], day)
        live = self.db.rows("SELECT t.*, s.data FROM trades t JOIN setups s ON s.id=t.setup_id AND s.mode=t.mode "
                            "AND s.strategy=t.strategy WHERE t.mode=? AND t.strategy=? AND t.status IN ('pending','filled')",
                            (self.mode, self.cfg.name))
        for t in live:
            s = setup_from_dict(json.loads(t["data"]))
            self.executor.place(t["setup_id"], s, t["risk_pct"], filled=t["status"] == "filled")
            self.state.open.append(Position(t["setup_id"], s.symbol, instruments.get(s.symbol).risk_group,
                                            t["risk_pct"], FAR))

    # -- one step -----------------------------------------------------------
    def step(self) -> dict:
        now = self.feed.now()
        new_bars = 0
        for s in self.symbols:
            df = self.m1[s]
            since = df.index[-1] + M1 if len(df) else now - self.history
            new = self.feed.m1_since(s, since)
            if len(new):
                new_bars += len(new)
                df = pd.concat([df, new])
                self.m1[s] = df[df.index >= now - self.history - pd.Timedelta(days=1)]
        self._feed_health(now)
        kill = self.db.kill_switch_on()
        if kill:
            for sid in self.executor.cancel_pending():
                self._book_not_filled(sid, "kill_switch", now)
        self._book(self.executor.update(self.m1), now)
        found = self._scan(now, kill)
        self._book(self.executor.update(self.m1), now)      # an order may already fill in known bars
        for bot in BOTS[1:]:
            self.db.heartbeat(bot, self.mode, "ok", now, commit=False)
        self.db.commit()
        return dict(new_bars=new_bars, setups=found, open=len(self.executor.orders))

    def _feed_health(self, now: pd.Timestamp):
        """Feed is 'stale' if the newest bar of any symbol is over 5 minutes old while the market is open."""
        lasts = [self.m1[s].index[-1] for s in self.symbols if len(self.m1[s])]
        oldest = min(lasts) if lasts else None
        status = "ok"
        if market_open(now) and (oldest is None or now - (oldest + M1) > STALE_AFTER):
            status = "stale"
            if not self._stale:
                self.db.event(now, self.mode, "health", "stale_feed",
                              f"Kurse veraltet: neueste Kerze {oldest:%H:%M} UTC" if oldest is not None
                              else "Keine Kurse vom Feed", commit=False)
        elif self._stale:
            self.db.event(now, self.mode, "health", "feed_ok", "Kurse wieder aktuell", commit=False)
        self._stale = status == "stale"
        self.db.heartbeat("feed", self.mode, status, oldest, commit=False)

    def _scan(self, now: pd.Timestamp, kill: bool) -> int:
        found = 0
        for sym in self.symbols:
            df = self.m1[sym]
            if not len(df):
                continue
            # an M15 candle counts as closed 5 seconds after its close, so its last M1 bar has arrived
            last_close = (now - pd.Timedelta(seconds=5)).floor("15min")
            t = self.last_scan[sym] + M15
            while t <= last_close:
                # wait until the candle's last minute has arrived; during a feed outage nothing is
                # scanned, so no candle is checked with missing minutes (a quiet minute without
                # ticks is accepted after 2 minutes while the feed is healthy)
                complete = df.index[-1] >= t - M1 or (not self._stale and now - t > pd.Timedelta(minutes=2))
                if not complete:
                    break
                if is_scan_time(t, self.cfg):
                    m15 = resample(df[df.index < t], self.cfg.structure_tf)
                    for s in self.scanner.on_close(sym, m15, t):
                        found += 1
                        self._handle(s, now, kill)
                self.last_scan[sym] = t
                t += M15
        return found

    def _handle(self, s: Setup, now, kill: bool):
        row = setup_row(s, self.mode, self.cfg)
        sid = row["id"]
        if self.db.has_setup(sid, self.mode, self.cfg.name):
            return
        side = "Long" if s.side == 1 else "Short"
        self.db.event(now, self.mode, "scanner", "setup", f"{s.symbol} {s.session} {side} Entry {s.entry:.5g} "
                      f"Stop {s.sl:.5g}", {"setup_id": sid}, commit=False)
        self.db.event(now, self.mode, "rater", "grade", f"{s.symbol}: Note {row['grade']} (nur Aufzeichnung)",
                      {"setup_id": sid}, commit=False)
        if now - s.order_time > LATE_AFTER:
            # found only after a data outage: the order would come too late in real trading
            row.update(decision="vetoed", veto="data_late")
            self.db.save_setup(row, commit=False)
            self.db.event(now, self.mode, "risk", "veto", f"{s.symbol}: zu spät erkannt (Datenlücke)",
                          {"setup_id": sid}, commit=False)
            return
        if s.skip_reason:
            row["decision"] = "skipped"
            self.db.save_setup(row, commit=False)
            return
        df = self.m1[s.symbol]
        spread = float(df["spread"].iloc[-1]) if len(df) and "spread" in df else None
        veto = self.rm.check(s, self.state, kill_switch=kill, live_spread=spread)
        if veto:
            row.update(decision="vetoed", veto=veto)
            self.db.save_setup(row, commit=False)
            self.db.event(now, self.mode, "risk", "veto", f"{s.symbol}: abgelehnt ({veto})", {"setup_id": sid},
                          commit=False)
            return
        row.update(decision="approved", risk_pct=self.risk.risk_pct)
        self.db.save_setup(row, commit=False)
        self.executor.place(sid, s, self.risk.risk_pct)
        self.state.open.append(Position(sid, s.symbol, instruments.get(s.symbol).risk_group, self.risk.risk_pct, FAR))
        self.db.save_trade(dict(setup_id=sid, mode=self.mode, strategy=self.cfg.name, symbol=s.symbol, side=s.side,
                                status="pending", fill_time=None, exit_time=None, exit_reason=None, r=None,
                                risk_pct=self.risk.risk_pct, pnl_pct=None), commit=False)
        self.db.event(now, self.mode, "executor", "order",
                      f"{s.symbol}: Limit-Order {side} {s.entry:.5g}, Stop {s.sl:.5g} ({self.executor.name})",
                      {"setup_id": sid}, commit=False)

    def _trade_base(self, sid: str) -> dict:
        r = self.db.rows("SELECT * FROM trades WHERE setup_id=? AND mode=? AND strategy=?",
                         (sid, self.mode, self.cfg.name))[0]
        return dict(r)

    def _pos(self, sid):
        return next((p for p in self.state.open if p.setup_id == sid), None)

    def _book_not_filled(self, sid: str, status: str, now):
        t = self._trade_base(sid)
        t.update(status=status)
        self.db.save_trade(t, commit=False)
        p = self._pos(sid)
        if p:
            self.state.close(p, None, trading_day(now.to_pydatetime()))
        self.db.event(now, self.mode, "executor", "order_gone", f"{t['symbol']}: Order weg ({status})",
                      {"setup_id": sid}, commit=False)

    def _book(self, updates, now):
        for u in updates:
            if u.kind == "not_filled":
                self._book_not_filled(u.sid, u.result.status, now)
                continue
            t = self._trade_base(u.sid)
            res = u.result
            if u.kind == "filled":
                t.update(status="filled", fill_time=res.fill_time)
                self.db.save_trade(t, commit=False)
                self.db.event(now, self.mode, "executor", "filled", f"{t['symbol']}: gefüllt", {"setup_id": u.sid},
                              commit=False)
                continue
            r = float(res.r)
            t.update(status="closed", fill_time=res.fill_time, exit_time=res.exit_time, exit_reason=res.exit_reason,
                     r=r, pnl_pct=r * t["risk_pct"])
            self.db.save_trade(t, commit=False)
            p = self._pos(u.sid)
            if p:
                self.state.close(p, r, trading_day(res.exit_time.to_pydatetime()))
            self.db.event(now, self.mode, "tracker", "trade_closed",
                          f"{t['symbol']} geschlossen: {r:+.2f}R ({res.exit_reason})", {"setup_id": u.sid},
                          commit=False)
