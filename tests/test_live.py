"""Step 1 of the demo plan: journal, scanner, rater, risk manager, replay."""
from __future__ import annotations

import pandas as pd
import pytest

from candles_helper import london_short_scenario, m1_from
from smcbot.backtest.engine import RiskConfig
from smcbot.live.db import DB
from smcbot.live.rater import grade
from smcbot.live.replay import compare_with_backtest, run_replay
from smcbot.live.risk import Position, RiskManager, RiskState
from smcbot.live.scanner import Scanner, is_scan_time, setup_id
from smcbot.strategy.detector import detect

T = lambda s: pd.Timestamp(f"2024-03-05 {s}", tz="UTC")


def test_scanner_finds_the_setup_only_at_its_order_candle():
    m15 = london_short_scenario()
    (batch,) = detect("EURUSD", m15)
    sc = Scanner()
    found = {}
    for t in m15.index + pd.Timedelta(minutes=15):
        for s in sc.on_close("EURUSD", m15, t):
            found[t] = s
    assert list(found) == [batch.order_time]
    assert found[batch.order_time].to_dict() == batch.to_dict()


def test_scanner_ignores_candles_after_the_close():
    m15 = london_short_scenario()
    (batch,) = detect("EURUSD", m15)
    a = Scanner().on_close("EURUSD", m15, batch.order_time)
    b = Scanner().on_close("EURUSD", m15[m15.index < batch.order_time], batch.order_time)
    assert [x.to_dict() for x in a] == [x.to_dict() for x in b]


def test_scan_times_are_only_inside_entry_windows():
    assert is_scan_time(T("08:30"))                     # London 08:30 (UTC in March)
    assert not is_scan_time(T("03:00"))                 # Asia
    assert not is_scan_time(pd.Timestamp("2024-03-09 09:00", tz="UTC"))   # Saturday


def test_setup_id_is_stable():
    (s,) = detect("EURUSD", london_short_scenario())
    assert setup_id(s) == "EURUSD-london-2024-03-05-20240305T0745-S"


def test_rater_gives_a_grade_and_its_points():
    (s,) = detect("EURUSD", london_short_scenario())
    g, pts = grade(s)
    assert g in "ABC"
    assert {"sweep_depth_ok", "fvg_size_ok", "target_is_liquidity", "low_cost_share"} <= set(pts)


def _pos(sid, sym, group, until="2024-03-05 12:00"):
    return Position(sid, sym, group, 0.5, pd.Timestamp(until, tz="UTC"))


def test_risk_manager_rules():
    (s,) = detect("EURUSD", london_short_scenario())
    rm, st = RiskManager(RiskConfig()), RiskState()
    assert rm.check(s, st) is None
    assert rm.check(s, st, kill_switch=True) == "kill_switch"
    st.open = [_pos("x", "GBPUSD", "usd_fx")]
    assert rm.check(s, st) == "same_risk_group_open"
    st.open = [_pos("x", "EURUSD", "usd_fx")]
    assert rm.check(s, st) == "position_open"
    st.open = [_pos(str(i), "XAUUSD", f"g{i}") for i in range(4)]      # 4 x 0.5% = 2%
    assert rm.check(s, st) == "max_open_risk"
    st.open = []
    day = pd.Timestamp("2024-03-05").date()
    st.day_losses[day] = 2
    assert rm.check(s, st) == "daily_loss_count"
    st.day_losses[day] = 1
    st.day_pnl_pct[day] = -1.5
    assert rm.check(s, st) == "daily_loss_pct"
    st.day_pnl_pct[day] = 0
    assert rm.check(s, st, live_spread=s.risk) == "spread_too_wide"


def test_risk_state_books_results():
    st = RiskState()
    p = _pos("a", "EURUSD", "usd_fx")
    st.open = [p]
    d = pd.Timestamp("2024-03-05").date()
    st.close(p, -1.0, d)
    assert st.open == [] and st.day_losses[d] == 1 and st.day_pnl_pct[d] == pytest.approx(-0.5)
    assert st.equity_pct == pytest.approx(99.5) and st.drawdown_pct == pytest.approx(0.5)


def test_replay_matches_backtest_and_fills_the_journal():
    m1 = {"EURUSD": m1_from(london_short_scenario())}
    db = DB(":memory:")
    counts = run_replay(db, m1, "2024-03-04", "2024-03-06")
    assert counts["setups"] == 1 and counts["approved"] == 1
    cmp = compare_with_backtest(db, m1, "2024-03-04", "2024-03-06")
    assert cmp["match"] == 1.0 and cmp["batch"] == 1
    (tr,) = db.rows("SELECT * FROM trades WHERE mode='replay'")
    assert tr["symbol"] == "EURUSD" and tr["status"] in ("closed", "expired", "cancelled_extreme")
    kinds = {r["kind"] for r in db.rows("SELECT kind FROM events")}
    assert {"setup", "grade", "approved", "order", "trade_closed", "replay_done"} <= kinds
    assert {r["bot"] for r in db.rows("SELECT bot FROM heartbeats")} >= {"scanner", "risk", "executor"}


def test_replay_respects_kill_switch():
    m1 = {"EURUSD": m1_from(london_short_scenario())}
    db = DB(":memory:")
    db.set("kill_switch", "on")
    counts = run_replay(db, m1, "2024-03-04", "2024-03-06")
    assert counts["approved"] == 0 and counts["vetoed"] == 1
    (row,) = db.rows("SELECT veto FROM setups")
    assert row["veto"] == "kill_switch"


def test_replay_twice_does_not_duplicate():
    m1 = {"EURUSD": m1_from(london_short_scenario())}
    db = DB(":memory:")
    run_replay(db, m1, "2024-03-04", "2024-03-06")
    run_replay(db, m1, "2024-03-04", "2024-03-06")
    assert len(db.rows("SELECT * FROM setups")) == 1
    assert len(db.rows("SELECT * FROM trades")) == 1
