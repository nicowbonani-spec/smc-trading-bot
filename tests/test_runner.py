"""Step 2: live runner with the paper executor, fed minute by minute."""
from __future__ import annotations

import pandas as pd

from candles_helper import london_short_scenario, m1_from
from smcbot.live.db import DB
from smcbot.live.feed import HistoricalFeed
from smcbot.live.replay import run_replay
from smcbot.live.runner import LiveRunner

START = pd.Timestamp("2024-03-05 06:00", tz="UTC")   # before the 08:30 setup
END = pd.Timestamp("2024-03-05 22:00", tz="UTC")


def _run(db, m1, until=END, start=START, runner=None):
    feed = HistoricalFeed(m1, start) if runner is None else runner.feed
    if runner is None:
        runner = LiveRunner(db, feed, ["EURUSD"])
        runner.start()
    while feed.now() < until:
        feed.advance()
        runner.step()
    return runner


def test_live_runner_gives_the_same_trade_as_the_replay():
    m1 = {"EURUSD": m1_from(london_short_scenario())}
    ref = DB(":memory:")
    run_replay(ref, m1, "2024-03-04", "2024-03-06")
    (want,) = ref.rows("SELECT * FROM trades")
    db = DB(":memory:")
    _run(db, m1)
    (got,) = db.rows("SELECT * FROM trades WHERE mode='paper'")
    assert got["setup_id"] == want["setup_id"]
    assert got["status"] == want["status"]
    assert got["r"] == want["r"] and got["exit_reason"] == want["exit_reason"]
    kinds = [r["kind"] for r in db.rows("SELECT kind FROM events ORDER BY id")]
    assert kinds[0] == "start" and "setup" in kinds and "order" in kinds


def test_setup_is_found_right_after_its_candle_closes():
    m1 = {"EURUSD": m1_from(london_short_scenario())}
    db = DB(":memory:")
    r = _run(db, m1, until=pd.Timestamp("2024-03-05 08:31", tz="UTC"))
    assert len(db.rows("SELECT * FROM setups")) == 1
    assert len(r.executor.orders) == 1


def test_restart_does_not_duplicate_or_lose_the_order(tmp_path):
    m1 = {"EURUSD": m1_from(london_short_scenario())}
    path = tmp_path / "live.db"
    db = DB(path)
    r1 = _run(db, m1, until=pd.Timestamp("2024-03-05 08:35", tz="UTC"))
    assert len(r1.executor.orders) == 1
    # crash and restart a few minutes later
    feed = HistoricalFeed(m1, pd.Timestamp("2024-03-05 08:40", tz="UTC"))
    db2 = DB(path)
    r2 = LiveRunner(db2, feed, ["EURUSD"])
    r2.start()
    assert len(r2.executor.orders) == 1 and len(r2.state.open) == 1
    _run(db2, m1, runner=r2)
    assert len(db2.rows("SELECT * FROM setups")) == 1
    (t,) = db2.rows("SELECT * FROM trades")
    assert t["status"] not in ("pending", "filled")


def test_kill_switch_cancels_pending_orders_and_blocks_new_ones():
    m1 = {"EURUSD": m1_from(london_short_scenario())}
    db = DB(":memory:")
    r = _run(db, m1, until=pd.Timestamp("2024-03-05 08:31", tz="UTC"))
    if r.executor.orders and not next(iter(r.executor.orders.values())).filled:
        db.set("kill_switch", "on")
        r.feed.advance()
        r.step()
        assert r.executor.orders == {}
        (t,) = db.rows("SELECT * FROM trades")
        assert t["status"] == "kill_switch"
        assert r.state.open == []


def _filled_scenario():
    """Same setup, but price comes back into the FVG at 08:45 and then falls to the target."""
    df = london_short_scenario()
    T = lambda s: pd.Timestamp(f"2024-03-05 {s}", tz="UTC")
    rows = {"08:30": (1.0982, 1.0984, 1.0980, 1.0983), "08:45": (1.0983, 1.0993, 1.0982, 1.0988),
            "09:00": (1.0988, 1.0989, 1.0970, 1.0972), "09:15": (1.0972, 1.0973, 1.0955, 1.0957),
            "09:30": (1.0957, 1.0958, 1.0940, 1.0942)}
    for ts, ohlc in rows.items():
        for k, col in enumerate(("open", "high", "low", "close")):
            df.loc[T(ts), f"{col}_bid"] = ohlc[k]
            df.loc[T(ts), f"{col}_ask"] = ohlc[k] + 0.0001
    later = df.index > T("09:30")
    for col in ("open", "high", "low", "close"):
        df.loc[later, f"{col}_bid"] = 1.0942
        df.loc[later, f"{col}_ask"] = 1.0943
    extra = pd.date_range(df.index[-1] + pd.Timedelta(minutes=15), periods=20, freq="15min", name="time")
    df = pd.concat([df, pd.DataFrame([df.iloc[-1].to_dict()] * 20, index=extra)])   # past the 16:00 NY time exit
    return m1_from(df)


def test_filled_trade_matches_replay_and_books_the_result():
    m1 = {"EURUSD": _filled_scenario()}
    ref = DB(":memory:")
    run_replay(ref, m1, "2024-03-04", "2024-03-06")
    (want,) = ref.rows("SELECT * FROM trades")
    assert want["status"] == "closed" and want["r"] > 0
    db = DB(":memory:")
    r = _run(db, m1)
    (got,) = db.rows("SELECT * FROM trades WHERE mode='paper'")
    assert (got["status"], got["r"], got["exit_reason"], got["fill_time"]) == \
        (want["status"], want["r"], want["exit_reason"], want["fill_time"])
    assert r.state.open == [] and r.state.equity_pct > 100


def test_restart_with_an_open_position_keeps_it():
    m1 = {"EURUSD": _filled_scenario()}
    db = DB(":memory:")
    r1 = _run(db, m1, until=pd.Timestamp("2024-03-05 08:58", tz="UTC"))
    (t,) = db.rows("SELECT * FROM trades")
    assert t["status"] == "filled"
    r2 = LiveRunner(db, HistoricalFeed(m1, pd.Timestamp("2024-03-05 09:05", tz="UTC")), ["EURUSD"])
    r2.start()
    assert next(iter(r2.executor.orders.values())).filled
    _run(db, m1, runner=r2)
    (t,) = db.rows("SELECT * FROM trades")
    assert t["status"] == "closed" and t["r"] > 0


def test_stale_feed_is_flagged():
    m1 = {"EURUSD": m1_from(london_short_scenario())}
    db = DB(":memory:")
    feed = HistoricalFeed(m1, START)
    r = LiveRunner(db, feed, ["EURUSD"])
    r.start()
    feed.advance()
    r.step()
    assert db.rows("SELECT status FROM heartbeats WHERE bot='feed'")[0]["status"] == "ok"
    feed.m1 = {"EURUSD": m1["EURUSD"][m1["EURUSD"].index < START]}    # feed stops delivering
    feed.advance(pd.Timedelta(minutes=10))
    r.step()
    assert db.rows("SELECT status FROM heartbeats WHERE bot='feed'")[0]["status"] == "stale"
    assert any(e["kind"] == "stale_feed" for e in db.rows("SELECT kind FROM events"))


def test_market_hours_skip_weekend_and_daily_pause():
    from smcbot.live.runner import market_open
    ny = lambda s: pd.Timestamp(s, tz="America/New_York").tz_convert("UTC")
    assert market_open(ny("2026-12-21 10:00"))          # Monday
    assert not market_open(ny("2026-12-21 17:30"))      # daily pause
    assert not market_open(ny("2026-12-26 12:00"))      # Saturday
    assert market_open(ny("2026-12-27 18:30"))          # Sunday evening open


def test_outage_delays_the_scan_and_a_late_setup_is_not_traded():
    m1 = {"EURUSD": m1_from(london_short_scenario())}
    full = m1["EURUSD"]
    db = DB(":memory:")
    feed = HistoricalFeed({"EURUSD": full[full.index < pd.Timestamp("2024-03-05 08:10", tz="UTC")]}, START)
    r = LiveRunner(db, feed, ["EURUSD"])
    r.start()
    while feed.now() < pd.Timestamp("2024-03-05 08:45", tz="UTC"):    # outage from 08:10
        feed.advance()
        r.step()
    assert db.rows("SELECT * FROM setups") == []                     # 08:30 candle not scanned blind
    assert r.last_scan["EURUSD"] < pd.Timestamp("2024-03-05 08:30", tz="UTC")
    feed.m1 = m1                                                     # data is back, minutes backfilled
    feed.advance()
    r.step()
    (s,) = db.rows("SELECT * FROM setups")
    assert s["decision"] == "vetoed" and s["veto"] == "data_late"
    assert db.rows("SELECT * FROM trades") == []


def test_replay_voids_a_trade_with_a_data_gap_like_the_backtest():
    from smcbot.backtest.engine import run_instrument
    m1 = _filled_scenario()
    hole = (m1.index >= pd.Timestamp("2024-03-05 09:00", tz="UTC")) & (m1.index < pd.Timestamp("2024-03-05 09:20", tz="UTC"))
    m1 = m1[~hole]
    bt = run_instrument("EURUSD", m1)
    assert list(bt["status"]) == ["excluded"]
    db = DB(":memory:")
    run_replay(db, {"EURUSD": m1}, "2024-03-04", "2024-03-06")
    (t,) = db.rows("SELECT * FROM trades")
    assert t["status"] == "excluded" and t["r"] is None and t["pnl_pct"] is None
