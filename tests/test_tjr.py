from datetime import date

import numpy as np
import pandas as pd
import pytest

from smcbot.backtest import tjr_test as bt
from smcbot.strategy.indicators import atr
from smcbot.strategy.tjr import SYMBOLS, IndexData, TjrConfig, _Day, day_signals, direction
from tests.candles_helper import frame

CFG = TjrConfig()


def dirs(rows):
    a = np.array(rows, float)
    h, l, c = a[:, 1], a[:, 2], a[:, 3]
    return direction(h, l, c, atr(h, l, c), CFG)


def random_m1(seed, days=6, price=5000.0):
    rng = np.random.default_rng(seed)
    n = days * 1440
    steps = rng.normal(0, 1.0, (n, 4)).cumsum(axis=1)
    base = price + np.concatenate([[0], steps[:-1, 3].cumsum()])
    pts = base[:, None] + np.column_stack([np.zeros(n), steps])
    rows = np.column_stack([pts[:, 0], pts.max(1), pts.min(1), pts[:, -1]])
    return frame(rows, "2023-06-04 22:00", "1min", 0.5)


def test_direction_flips_on_close_beyond_swing_not_on_wick():
    base = [(10, 11, 9, 10)] * 16
    swing = [(10, 12, 9.5, 11), (11, 11.5, 9.6, 10), (10, 11, 9.7, 10)]          # swing high at 12
    wick = [(10, 12.5, 9.8, 11.9)]
    close = [(11.9, 13, 11.5, 12.6)]
    d = dirs(base + swing + wick + close)
    assert d[-2] != 1 and d[-1] == 1


def test_direction_flips_on_inverse_fvg_before_the_swing_breaks():
    base = [(10, 11, 9, 10)] * 16
    up = [(10, 12, 9.5, 11), (11, 11.5, 9.6, 10), (10, 11, 9.7, 10), (10, 14, 10, 14),
          (14, 18, 13.9, 18), (18, 20, 17, 19.5)]                                # gaps 11-13.9 and 14-17
    d = dirs(base + up + [(19.5, 19.6, 14.5, 14.5), (14.5, 14.6, 10.7, 10.8)])
    assert d[-3] == 1 and d[-2] == 1          # through the upper gap only: still up
    assert d[-1] == -1                        # closed through both, still above the swing low (9.5)


@pytest.mark.parametrize("seed", range(4))
def test_no_lookahead(seed):
    m1 = {s: random_m1(seed * 10 + i) for i, s in enumerate(SYMBOLS)}
    full = {s: IndexData(s, m1[s], CFG) for s in SYMBOLS}
    n = 0
    for d in (date(2023, 6, 7), date(2023, 6, 8), date(2023, 6, 9)):
        for sig in day_signals(full, d) or []:
            n += 1
            cut = {s: IndexData(s, m1[s][m1[s].index < sig.entry_time], CFG) for s in SYMBOLS}
            again = day_signals(cut, d, min_coverage=0.0)
            assert again[-1] == sig
            assert sig.sweep_time < sig.flip_time < sig.entry_time
            ny = sig.entry_time.tz_convert("America/New_York")
            assert (9, 30) < (ny.hour, ny.minute) <= (11, 0)
            assert sig.side * (sig.price - sig.stop_base) > 0
            assert all(sig.side * (t - sig.price) > 0 for t in sig.targets)
    assert n >= 0


def test_signals_exist_on_random_data_and_both_indexes_agree():
    found = 0
    for seed in range(12):
        m = random_m1(seed)
        same = {SYMBOLS[0]: IndexData(SYMBOLS[0], m, CFG), SYMBOLS[1]: IndexData(SYMBOLS[1], m, CFG)}
        for d in (date(2023, 6, 7), date(2023, 6, 8)):
            for sig in day_signals(same, d):
                found += 1
                for s in SYMBOLS:
                    assert _Day(same[s], d).m5_dir(sig.entry_time.as_unit("ns").value)[0] == sig.side
    assert found > 5


def test_opposite_index_blocks_the_trade():
    m = random_m1(3)
    mirror = m.copy()
    for k in ("open", "close"):
        mirror[f"{k}_bid"] = 10000 - m[f"{k}_bid"]
    mirror["high_bid"], mirror["low_bid"] = 10000 - m["low_bid"], 10000 - m["high_bid"]
    data = {SYMBOLS[0]: IndexData(SYMBOLS[0], m, CFG), SYMBOLS[1]: IndexData(SYMBOLS[1], mirror, CFG)}
    for d in (date(2023, 6, 7), date(2023, 6, 8), date(2023, 6, 9)):
        assert day_signals(data, d) == []


def test_missing_data_skips_the_day():
    m = random_m1(1)
    hole = m[(m.index < "2023-06-07 13:00") | (m.index > "2023-06-07 13:30")]
    data = {SYMBOLS[0]: IndexData(SYMBOLS[0], m, CFG), SYMBOLS[1]: IndexData(SYMBOLS[1], hole, CFG)}
    assert day_signals(data, date(2023, 6, 7)) is None


def test_backtest_one_trade_a_day_and_costs_hurt():
    ms = [random_m1(s) for s in range(30)]
    r1, r3 = [], []
    for m in ms:
        data = {s: IndexData(s, m, CFG) for s in SYMBOLS}
        sig, _ = bt.all_signals(data, [date(2023, 6, 7), date(2023, 6, 8)])
        for mult, acc in ((1.0, r1), (3.0, r3)):
            t = bt.backtest(sig, {s: bt.Market(s, m, mult) for s in SYMBOLS})
            if len(t):
                assert t["day"].is_unique and (t["rr1"] >= 1).all()
                assert t["r"].min() > -2
                acc += t["r"].tolist()
    assert len(r1) > 3 and np.mean(r3) < np.mean(r1)


def test_news_days_and_holidays_are_not_traded():
    days = bt.trading_days(date(2023, 1, 1), date(2023, 12, 31))
    assert date(2023, 7, 12) not in days and date(2023, 12, 13) not in days
    assert date(2023, 7, 4) not in days and date(2023, 7, 11) in days
    assert 205 < len(days) < 225


def test_after_the_open_older_gaps_do_not_hold_the_direction():
    base = [(10, 11, 9, 10)] * 16
    up = [(10, 12, 9.5, 11), (11, 11.5, 9.6, 10), (10, 11, 9.7, 10), (10, 14, 10, 14),
          (14, 18, 13.9, 18), (18, 20, 17, 19.5), (19.5, 19.6, 13.2, 13.5)]     # gaps 11-13.9 and 14-17
    a = np.array(base + up, float)
    h, l, c = a[:, 1], a[:, 2], a[:, 3]
    opened = np.arange(len(c)) >= len(c) - 3          # the open falls between the two gaps
    assert direction(h, l, c, atr(h, l, c), CFG)[-1] == 1
    assert direction(h, l, c, atr(h, l, c), CFG, opened)[-1] == -1


def test_opposite_sweep_keeps_the_running_setup():
    m = random_m1(5)
    q = _Day(IndexData(SYMBOLS[0], m, CFG), date(2023, 6, 7))
    q.live = [("a", float(q.h[250]) - 0.01, True), ("b", float(q.l[251]) + 0.01, False)]
    q.data.swings = lambda now: []
    q.step(int(q.t[250]))
    q.step(int(q.t[251]))
    assert set(q.setups) == {-1, 1}


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("exits, rr, expected", [
    ("levels", [0.3, 0.7, 1.2, 1.8], (1.2, 1.8)),
    ("levels", [0.3, 0.7], None),
    ("early_1r", [0.3, 0.7, 1.2, 1.8], (1.0, 1.8)),
    ("early_1r", [0.7, 1.2], (1.0, None)),
    ("early_1r", [0.7], None),
    ("near_level", [0.3, 0.7, 0.9, 1.2, 1.8], (0.7, 1.2)),
    ("near_level", [1.2, 1.8], (1.2, 1.8)),
    ("near_level", [0.7], (0.7, None)),
    ("near_level", [0.3], None),
])
def test_exit_variants_pick_the_written_targets(side, exits, rr, expected):
    got = bt.pick_targets([100 + side * 10 * x for x in rr], 100.0, side, 10.0, TjrConfig(exits=exits))
    if expected is None:
        assert got is None
    else:
        assert got == tuple(None if x is None else pytest.approx(100 + side * 10 * x) for x in expected)


@pytest.mark.parametrize("name", ["indizes", "fx", "gold"])
def test_m15_setup_has_no_lookahead_and_respects_its_sessions(name):
    from scripts.run_tjr_m15 import CFG as BIG, GROUPS
    symbols, sessions = GROUPS[name]
    n = 0
    for seed in range(5):
        shared = random_m1(seed, days=8)
        m1 = {s: shared for s in symbols}           # same prices, so the markets agree
        full = {s: IndexData(s, m1[s], BIG) for s in symbols}
        for d in (date(2023, 6, 8), date(2023, 6, 9)):
            for ses in sessions:
                a, b = (pd.Timestamp(x) for x in ses.entry.bounds_utc(d))
                for sig in day_signals(full, d, 0.95, symbols, ses):
                    n += 1
                    cut = {s: IndexData(s, m1[s][m1[s].index < sig.entry_time], BIG) for s in symbols}
                    assert sig in day_signals(cut, d, 0.0, symbols, ses)
                    assert a < sig.entry_time <= b and sig.entry_time.minute % 5 == 0
                    assert sig.flip_time.minute % 15 == 0
    assert n > 3


def test_later_session_is_blocked_while_a_trade_is_open(monkeypatch):
    import scripts.run_tjr_m15 as big
    ts = lambda x: pd.Timestamp(f"2023-06-07 {x}", tz="UTC")  # noqa: E731
    rows = {"london": ("08:00", "13:30"), "new_york": ("13:00", "14:00")}
    monkeypatch.setattr(big, "backtest", lambda sigs, m, c: pd.DataFrame(
        [dict(day=1, entry_time=ts(rows[sigs][0]), exit_time=ts(rows[sigs][1]))]))
    assert big.run_group({"london": "london", "new_york": "new_york"}, {})["session"].tolist() == ["london"]
    rows["london"] = ("08:00", "09:00")
    assert len(big.run_group({"london": "london", "new_york": "new_york"}, {})) == 2
