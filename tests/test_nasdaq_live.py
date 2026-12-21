"""The Nasdaq paper bot, fed minute by minute."""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from smcbot.live import nasdaq
from smcbot.live.db import DB
from smcbot.live.feed import HistoricalFeed
from smcbot.live.nasdaq import MODE, SYMBOL, NasdaqRunner, is_trading_day
from smcbot.research import nasdaq_fit, nasdaq_ride

SPREAD = nasdaq_ride.SPREAD_SHARE * 10_000


def market(seed=0, days=60):
    """Random walk whose sessions open at 10,000, so the backtest spread is the same every day."""
    idx = pd.date_range("2021-08-02", periods=days * 1440, freq="1min", tz="America/New_York")
    rng = np.random.default_rng(seed)
    step = pd.Series(rng.normal(0, 3e-4, len(idx)), index=idx)
    minute = idx.hour * 60 + idx.minute
    walk = step.groupby(idx.normalize()).cumsum()
    at_open = walk[minute == 570].groupby(lambda t: t.normalize()).first()
    price = 10_000 * np.exp(walk - at_open.reindex(idx.normalize()).to_numpy())
    df = pd.DataFrame({f"{x}_bid": price for x in ("open", "high", "low", "close")})
    df["spread"] = SPREAD
    df = df[df.index.dayofweek < 5]
    return df.tz_convert("UTC").rename_axis("time")


def run(db, m1, start, end, runner=None):
    if runner is None:
        runner = NasdaqRunner(db, HistoricalFeed({SYMBOL: m1}, pd.Timestamp(start, tz="America/New_York").tz_convert("UTC")),
                              min_spread=0)
        runner.start()
    while runner.feed.now() < pd.Timestamp(end, tz="America/New_York"):
        runner.feed.advance()
        runner.step()
    return runner


@pytest.fixture(scope="module")
def backtest():
    m1 = market()
    mk = nasdaq_fit.Market(m1)
    trades = {mk.times[t.entry_i].date(): (t, mk.times[t.exit_i]) for t in nasdaq_ride.ride_to_close(mk)}
    return m1, trades


def test_live_bot_makes_exactly_the_backtest_trades(backtest):
    m1, trades = backtest
    want = {d: t for d, (t, _) in trades.items() if date(2021, 9, 8) <= d <= date(2021, 9, 24)}
    assert len(want) >= 3
    db = DB(":memory:")
    run(db, m1, "2021-09-08 09:00", "2021-09-24 16:30")
    got = db.rows("SELECT * FROM trades WHERE mode=?", (MODE,))
    assert {t["setup_id"][-10:] for t in got} == {str(d) for d in want}
    for t in got:
        w = want[date.fromisoformat(t["setup_id"][-10:])]
        assert t["r"] == pytest.approx(w.r, abs=1e-9)
        assert t["pnl_pct"] == pytest.approx(w.r * nasdaq_ride.RISK)
        data = json.loads(db.rows("SELECT data FROM setups WHERE id=?", (t["setup_id"],))[0]["data"])
        assert data["r_backtest_costs"] == pytest.approx(w.r, abs=1e-9)


def test_restart_keeps_the_open_trade_and_books_it_once(backtest, tmp_path):
    m1, trades = backtest
    day, (want, _) = next((d, t) for d, t in trades.items()
                          if d >= date(2021, 9, 8) and t[0].exit_i - t[0].entry_i > 30)
    entry = m1.index[want.entry_i]
    path = tmp_path / "live.db"
    ny = lambda t: str(t.tz_convert("America/New_York").tz_localize(None))  # noqa: E731
    r = run(DB(path), m1, f"{day} 09:00", ny(entry + pd.Timedelta(minutes=10)))
    assert r.step() == "filled"
    db = DB(path)
    run(db, m1, ny(entry + pd.Timedelta(minutes=20)), f"{day} 16:10")
    (t,) = db.rows("SELECT * FROM trades")
    assert t["status"] == "closed" and t["r"] == pytest.approx(want.r, abs=1e-9)
    assert len(db.rows("SELECT * FROM events WHERE kind='trade_closed'")) == 1


def test_missed_breakout_is_written_down_but_not_traded(backtest):
    m1, trades = backtest
    day, (want, _) = next((d, t) for d, t in trades.items() if d >= date(2021, 9, 8))
    late = (m1.index[want.entry_i] + pd.Timedelta(minutes=5)).tz_convert("America/New_York").tz_localize(None)
    db = DB(":memory:")
    run(db, m1, str(late), f"{day} 16:10")
    (s,) = db.rows("SELECT * FROM setups")
    assert (s["decision"], s["veto"]) == ("vetoed", "data_late")
    assert not db.rows("SELECT * FROM trades")


def test_kill_switch_blocks_new_trades(backtest):
    m1, trades = backtest
    day = next(d for d in trades if d >= date(2021, 9, 8))
    db = DB(":memory:")
    db.set("kill_switch", "on")
    run(db, m1, f"{day} 09:00", f"{day} 16:10")
    assert db.rows("SELECT veto FROM setups")[0]["veto"] == "kill_switch"
    assert not db.rows("SELECT * FROM trades")


@pytest.mark.parametrize("floor, used", [(0, 0.5), (1.8, 1.8)])
def test_live_spread_is_logged_and_used_above_the_floor(backtest, floor, used):
    m1, trades = backtest
    day, (want, _) = next((d, t) for d, t in trades.items() if d >= date(2021, 9, 8))

    class Quoted(HistoricalFeed):
        def quote(self, symbol):
            return 10_000.0, 10_000.5

    db = DB(":memory:")
    r = NasdaqRunner(db, Quoted({SYMBOL: m1}, pd.Timestamp(f"{day} 09:00", tz="America/New_York").tz_convert("UTC")),
                     min_spread=floor)
    r.start()
    run(db, m1, None, f"{day} 16:10", r)
    data = json.loads(db.rows("SELECT data FROM setups")[0]["data"])
    assert data["live_spread"] == 0.5 and data["spread"] == used and data["model_spread"] == pytest.approx(SPREAD)
    assert db.rows("SELECT entry FROM setups")[0]["entry"] == pytest.approx(m1["open_bid"].iloc[want.entry_i] + 1.5 * used)
    (log,) = db.rows("SELECT data FROM events WHERE kind='spread'")
    assert json.loads(log["data"])["median"] == 0.5


def test_short_us_days_are_skipped():
    assert not is_trading_day(date(2026, 12, 24)) and not is_trading_day(date(2026, 12, 25))
    assert not is_trading_day(date(2026, 12, 26)) and is_trading_day(date(2026, 12, 22))
    assert nasdaq.BOTS[0] == "feed"
