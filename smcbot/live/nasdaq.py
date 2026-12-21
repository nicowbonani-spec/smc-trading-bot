"""Second paper bot: ride big Nasdaq up days to the close.

Runs in its own process with its own journal mode ("nasdaq"), so its account,
events and heartbeats never mix with the SMC bot. The rules are the frozen ones
in smcbot/research/nasdaq_ride.py; this file only decides WHEN to call them.

All state is in the journal. Every step looks at the closed M1 bars again, so
after a restart the bot carries on with the open trade, and a breakout that
happened while it was off is written down as missed, never traded late.

Fills are the backtest's: entry at the open of the next minute plus spread and
slippage. The spread is the live MT5 one, but at least MIN_SPREAD: the
MetaQuotes demo quotes a flat 0.9 points and cannot trade the index, so its
spread is only indicative. What the trade would have made with the backtest's
(higher) assumed spread is stored next to it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from ..data.calendar import is_us_holiday
from ..research import nasdaq_ride as rules
from ..research.nasdaq_fit import LAST_MINUTE, MAX_HOLE_DAYS, Market
from ..timeutil import NEW_YORK
from .db import DB

MODE, STRATEGY, SYMBOL = "nasdaq", "nasdaq_ride", "NAS100"
VERSION = f"nasdaq_ride-v1 (Band {rules.BAND}, Stop {rules.STOP_ATR} ATR, Risiko {rules.RISK} %)"
MIN_SPREAD = 1.8          # points, published by a raw-spread broker (IC Markets, Dec 2026)
MIN = pd.Timedelta(minutes=1)
HISTORY = pd.Timedelta(days=45)
LATE_AFTER = pd.Timedelta(minutes=2)
STALE_AFTER = pd.Timedelta(minutes=5)
BOTS = ("feed", "scanner", "risk", "executor", "tracker")


def is_trading_day(d: date) -> bool:
    """Full US stock market days only. The backtest left out the short days too."""
    short = (d.month, d.day) in ((7, 3), (12, 24))
    return d.weekday() < 5 and not is_us_holiday(d) and not short


@dataclass
class Day:
    """What the rules need to know before the open, from finished sessions only."""
    date: date
    prev_close: float
    atr: float
    usual: np.ndarray       # average move from the open, per minute of the session

    @property
    def start(self) -> pd.Timestamp:
        return pd.Timestamp(self.date).tz_localize(NEW_YORK) + pd.Timedelta(hours=9, minutes=30)

    @classmethod
    def prepare(cls, m1: pd.DataFrame, day: date) -> "Day | None":
        before = m1[m1.index < pd.Timestamp(day).tz_localize(NEW_YORK)]
        if before.empty:
            return None
        mk = Market(before)
        d = mk.daily
        if d.empty or (pd.Timestamp(day) - d.index[-1]).days > MAX_HOLE_DAYS:
            return None
        in_block = (d["block"] == d["block"].iloc[-1]).to_numpy()
        moves = np.abs(mk.close / d["o"].to_numpy()[:, None] - 1)[in_block][-14:]
        ranges = d["tr"][in_block].dropna()[-14:]
        if len(moves) < 14 or len(ranges) < 14:
            return None
        return cls(day, float(d["c"].iloc[-1]), float(ranges.mean()), moves.mean(axis=0))


class NasdaqRunner:
    def __init__(self, db: DB, feed, feed_symbol: str = SYMBOL, min_spread: float = MIN_SPREAD):
        self.db, self.feed, self.feed_symbol = db, feed, feed_symbol
        self.min_spread = min_spread
        self.m1 = pd.DataFrame()
        self.day: Day | None = None
        self.prepared_for: date | None = None
        self.spreads: list[float] = []
        self.stale = False

    def start(self):
        now = self.feed.now()
        self.m1 = self.feed.m1_since(self.feed_symbol, now - HISTORY)
        self.db.set(f"{MODE}_strategy", VERSION)
        if not self.db.get(f"{MODE}_period"):
            self.db.set(f"{MODE}_period", f"seit {now:%d.%m.%Y %H:%M} UTC, Kurse: {self.feed.describe()} {self.feed_symbol}")
        self._event(now, "tracker", "start", f"Nasdaq-Bot gestartet ({self.feed_symbol}, {len(self.m1)} Minutenkerzen geladen)")
        self.db.commit()

    # -- one step -----------------------------------------------------------
    def step(self) -> str | None:
        """Returns the status of today's trade, if there is one."""
        try:
            return self._step()
        except Exception:
            self.db.con.rollback()       # the next step does the whole thing again
            raise

    def _step(self) -> str | None:
        now = self.feed.now()
        since = self.m1.index[-1] + MIN if len(self.m1) else now - HISTORY
        new = self.feed.m1_since(self.feed_symbol, since)
        if len(new):
            self.m1 = pd.concat([self.m1, new])
            self.m1 = self.m1[self.m1.index >= now - HISTORY - pd.Timedelta(days=1)]
        today = now.tz_convert(NEW_YORK).date()
        self._prepare(today, now)
        quote = self.feed.quote(self.feed_symbol)
        self._health(now, today)
        self._watch_spread(now, quote)
        self._finish_open_trades(now)
        if self.day and not self.db.has_setup(self._sid(today), MODE, STRATEGY):
            self._look_for_breakout(now, quote)
            self._finish_open_trades(now)
        for bot in BOTS[1:]:
            self.db.heartbeat(bot, MODE, "ok", now, commit=False)
        self.db.commit()
        rows = self.db.rows("SELECT status FROM trades WHERE setup_id=? AND mode=?", (self._sid(today), MODE))
        return rows[0]["status"] if rows else None

    def _prepare(self, today: date, now):
        if self.prepared_for == today:
            return
        self.day, self.spreads = None, []
        if is_trading_day(today):
            self.day = Day.prepare(self.m1, today)
            if self.day is None:
                self._event(now, "scanner", "no_history", "Zu wenig Kursgeschichte für heute, es wird nicht gehandelt")
        self.prepared_for = today

    def _health(self, now, today: date):
        last = self.m1.index[-1] if len(self.m1) else None
        ny = now.tz_convert(NEW_YORK)
        session = is_trading_day(today) and 9 * 60 + 36 <= ny.hour * 60 + ny.minute < 16 * 60
        stale = session and (last is None or now - (last + MIN) > STALE_AFTER)
        if stale != self.stale:
            self._event(now, "health", "stale_feed" if stale else "feed_ok",
                        "Nasdaq-Kurse veraltet" if stale else "Nasdaq-Kurse wieder aktuell")
            self.stale = stale
        self.db.heartbeat("feed", MODE, "stale" if stale else "ok", last, commit=False)

    def _watch_spread(self, now, quote):
        """Collect the live spread from 10:00 to 16:00 New York, one summary per day in the log."""
        if self.day is None:
            return
        minute = (now - self.day.start) / MIN
        if quote and rules.FIRST_CHECK <= minute < 390:
            self.spreads.append(quote[1] - quote[0])
        elif minute >= 390 and self.spreads:
            s, model = np.array(self.spreads), rules.SPREAD_SHARE * self.day.prev_close
            data = dict(date=str(self.day.date), median=float(np.median(s)), p90=float(np.quantile(s, 0.9)),
                        max=float(s.max()), model=float(model), samples=len(s))
            self._event(now, "tracker", "spread", f"Spread heute: Median {data['median']:.2f}, 90 % unter {data['p90']:.2f}, "
                        f"Maximum {data['max']:.2f} Punkte (Backtest rechnet mit {model:.2f})", data)
            self.spreads = []

    # -- entry --------------------------------------------------------------
    @staticmethod
    def _sid(day: date) -> str:
        return f"{SYMBOL}-{day.isoformat()}"

    def _look_for_breakout(self, now, quote):
        day = self.day
        bars = self.m1[(self.m1.index >= day.start) & (self.m1.index < day.start + pd.Timedelta(minutes=390))]
        if bars.empty or bars.index[0] >= day.start + pd.Timedelta(minutes=5):
            return                                        # no opening price: the backtest skips such days
        day_open = float(bars["open_bid"].iloc[0])
        for m in range(rules.FIRST_CHECK - 1, rules.LAST_CHECK, rules.STEP):
            bar = day.start + pd.Timedelta(minutes=m)
            if bars.index[-1] < bar:
                return                                    # this minute has not closed yet
            price = float(bars["close_bid"][:bar].iloc[-1])
            side = rules.breakout(price, day_open, day.prev_close, day.usual[m])
            if side:
                return self._handle(side, bar + MIN, price, day_open, now, quote)

    def _handle(self, side: int, at, price: float, day_open: float, now, quote):
        sid = self._sid(self.day.date)
        stop_dist = rules.STOP_ATR * self.day.atr
        kill = self.db.kill_switch_on()
        skip = "down_day" if side < 0 else None
        veto = None if skip else "data_late" if now - at > LATE_AFTER else "kill_switch" if kill else None
        live = quote[1] - quote[0] if quote else float(self.m1["spread"].iloc[-1])
        data = dict(day_open=day_open, prev_close=self.day.prev_close, atr=self.day.atr, stop_dist=stop_dist,
                    signal_price=price, seen_at=now, live_bid=quote[0] if quote else None,
                    live_ask=quote[1] if quote else None, live_spread=live,
                    spread=max(live, self.min_spread), model_spread=rules.SPREAD_SHARE * day_open)
        decision = "skipped" if skip else "vetoed" if veto else "approved"
        self.db.save_setup(dict(
            id=sid, mode=MODE, strategy=STRATEGY, version=VERSION, symbol=SYMBOL, session="newyork", side=side,
            order_time=at, expiry=self.day.start + pd.Timedelta(minutes=LAST_MINUTE + 1), entry=price,
            sl=price - side * stop_dist, skip_reason=skip, decision=decision, veto=veto,
            risk_pct=rules.RISK if decision == "approved" else None, data=json.dumps(data, default=str)), commit=False)
        what = "nach oben" if side > 0 else "nach unten"
        note = {"skipped": "heute kein Trade", "approved": "Kauf zur nächsten Minute",
                "vetoed": "zu spät gesehen, kein Trade" if veto == "data_late" else "Not-Aus aktiv, kein Trade"}[decision]
        self._event(now, "scanner", "setup", f"Ausbruch {what} bei {price:.1f}: {note}", {"setup_id": sid})
        if decision == "approved":
            self.db.save_trade(dict(setup_id=sid, mode=MODE, strategy=STRATEGY, symbol=SYMBOL, side=1, status="pending",
                                    fill_time=None, exit_time=None, exit_reason=None, r=None, risk_pct=rules.RISK,
                                    pnl_pct=None), commit=False)

    # -- open trade -----------------------------------------------------------
    def _finish_open_trades(self, now):
        for t in self.db.rows("SELECT * FROM trades WHERE mode=? AND strategy=? AND status IN ('pending','filled')",
                              (MODE, STRATEGY)):
            self._follow(dict(t), now)

    def _follow(self, t: dict, now):
        s = dict(self.db.rows("SELECT * FROM setups WHERE id=? AND mode=? AND strategy=?", (t["setup_id"], MODE, STRATEGY))[0])
        data = json.loads(s["data"])
        if t["status"] == "pending" and self.db.kill_switch_on():
            t["status"] = "cancelled_kill"
            self.db.save_trade(t, commit=False)
            self._event(now, "executor", "order_gone", "Kauf storniert (Not-Aus)", {"setup_id": s["id"]})
            return
        start, end = pd.Timestamp(s["order_time"]), pd.Timestamp(s["expiry"])     # end: 15:59, close of the last bar
        bars = self.m1[(self.m1.index >= start) & (self.m1.index < end)]
        over = now >= end + LATE_AFTER or (len(self.m1) and self.m1.index[-1] >= end - MIN)
        if bars.empty:
            if over:
                t["status"] = "no_data"
                self.db.save_trade(t, commit=False)
                self._event(now, "executor", "order_gone", "Kein Kurs nach dem Signal, Trade zählt nicht", {"setup_id": s["id"]})
            return
        if t["status"] == "pending":
            entry = float(bars["open_bid"].iloc[0]) + 1.5 * data["spread"]
            s.update(entry=entry, sl=entry - data["stop_dist"])
            self.db.save_setup(s, commit=False)
            t.update(status="filled", fill_time=bars.index[0])
            self.db.save_trade(t, commit=False)
            self._event(now, "executor", "filled", f"Gekauft bei {entry:.1f}, Stop {s['sl']:.1f}, "
                        f"gerechneter Spread {data['spread']:.2f} Punkte (live {data['live_spread']:.2f})",
                        {"setup_id": s["id"]})
        real = self._result(bars, data["spread"], data["stop_dist"], over)
        if real is None:
            return
        r, exit_time, reason = real
        model = self._result(bars, data["model_spread"], data["stop_dist"], True)
        data["r_backtest_costs"] = model[0]
        s["data"] = json.dumps(data)
        self.db.save_setup(s, commit=False)
        t.update(status="closed", exit_time=exit_time, exit_reason=reason, r=r, pnl_pct=r * t["risk_pct"])
        self.db.save_trade(t, commit=False)
        self._event(now, "tracker", "trade_closed", f"Geschlossen: {r:+.2f}R (mit Backtest-Spread {model[0]:+.2f}R)",
                    {"setup_id": s["id"]})

    @staticmethod
    def _result(bars: pd.DataFrame, spread: float, stop_dist: float, over: bool):
        """(R, exit time, reason) with the given spread, None while the trade is still open."""
        o, l, c = (bars[f"{x}_bid"].to_numpy() for x in ("open", "low", "close"))
        slip = spread / 2
        entry, last = o[0] + spread + slip, len(o) - 1
        hit = rules.follow_stop(o, l, c, 0, last, entry, stop_dist, slip)
        if hit is None and not over:
            return None
        price, j, reason = hit or (c[last] - slip, last, "time_exit")
        return float((price - entry) / stop_dist), bars.index[j] + MIN, reason

    def _event(self, at, bot: str, kind: str, message: str, data: dict | None = None):
        self.db.event(at, MODE, bot, kind, message, data, commit=False)
