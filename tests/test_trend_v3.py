import numpy as np
import pandas as pd
import pytest

from smcbot.research import trend_v3 as T


def _market(drift, seed, start="2005-01-03", end="2012-12-31", vol=0.01, price=100.0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, end)
    r = rng.normal(drift, vol, len(idx))
    c = price * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]] * np.exp(rng.normal(0, vol / 4, len(idx)))
    hi = np.maximum(o, c) * (1 + abs(rng.normal(0, vol / 2, len(idx))))
    lo = np.minimum(o, c) * (1 - abs(rng.normal(0, vol / 2, len(idx))))
    return pd.DataFrame({"open": o, "high": hi, "low": lo, "close": c}, index=idx)


def _data(drifts):
    raw = {s: _market(d, k) for k, (s, d) in enumerate(drifts.items())}
    return T.prepare(raw, list(raw))


def test_filename_mapping():
    assert T.symbol_from_filename("es_f_d.csv") == "es.f"
    assert T.symbol_from_filename("^dax_d.csv") == "^dax"
    assert T.symbol_from_filename("EURUSD_d.csv") == "eurusd"
    assert T.symbol_from_filename("aapl_us_d.csv") == "aapl.us"


def test_signal_values_are_thirds():
    d = _data({"eurusd": 0.0})["eurusd"]["signal"].dropna()
    assert set(np.round(d.unique(), 6)) <= {-1.0, round(-1 / 3, 6), round(1 / 3, 6), 1.0}


def test_roll_gap_is_removed():
    df = _market(0.0, 1, vol=0.005)
    df.loc[df.index[500]:, ["open", "high", "low", "close"]] += 20  # fake roll
    adj, rolls = T.remove_roll_gaps(df)
    assert df.index[500] in rolls
    jump = adj["open"].iloc[500] - adj["close"].iloc[499]
    assert abs(jump) < 1


def test_trend_profits_and_risk_caps_hold():
    data = _data({"es.f": 0.0008, "xauusd": -0.0008, "eurusd": 0.0006, "cl.f": 0.0007})
    r = T.run(data, {}, "2007-01-01", "2012-12-31")
    st = T.stats(r)
    assert st["final"] > 1.0 and st["pf"] > 1.0
    # open risk never above 2% of equity, any group never above 0.4%
    assert st["max_dd"] < 0.15


def test_group_cap_scales_a_crowded_group():
    risk = {"es.f": 0.0025, "nq.c": 0.0025, "^dax": 0.0025, "eurusd": 0.0025}
    k = T._group_scale(risk)
    idx = sum(risk[s] * k[s] for s in ("es.f", "nq.c", "^dax"))
    assert idx == pytest.approx(T.GROUP_CAP)
    assert k["eurusd"] == pytest.approx(1.0)


def test_total_cap():
    risk = {m.symbol: 0.0025 for m in T.MARKETS}
    k = T._group_scale(risk)
    assert sum(risk[s] * k[s] for s in risk) <= T.OPEN_RISK_CAP + 1e-12


def test_costs_reduce_result():
    data = _data({"es.f": 0.0008, "eurusd": 0.0006})
    costs = {s: T.Cost(0.001, 0.0001, -0.0002, -0.0002) for s in data}
    a = T.stats(T.run(data, {}, "2007-01-01", "2012-12-31"))["final"]
    b = T.stats(T.run(data, costs, "2007-01-01", "2012-12-31"))["final"]
    c = T.stats(T.run(data, costs, "2007-01-01", "2012-12-31", cost_mult=1.5))["final"]
    assert a > b > c


def test_daily_stop_caps_crash_day(monkeypatch):
    monkeypatch.setattr(T, "STOP_ATR", 50.0)   # emergency stop out of the way
    data = _data({"es.f": 0.001, "xauusd": 0.001, "eurusd": 0.001, "zn.f": 0.001, "hg.f": 0.001, "cl.f": 0.001})
    # crash all markets intraday on one day while in a long trend
    d = data["es.f"].index[1500]
    for s in data:
        data[s].loc[d, "low"] = data[s].loc[d, "open"] * 0.7
    r = T.run(data, {}, "2007-01-01", "2012-12-31")
    day_ret = r.curve.loc[d, "ret"]
    assert day_ret >= -0.021
    assert any(e[1].startswith("Tagesstopp") for e in r.events if e[0] == d)


def test_random_benchmark_keeps_signal_distribution():
    data = _data({"eurusd": 0.0003, "gbpusd": -0.0002})
    sh = T.shifted_signals(data, seed=1)
    for s in data:
        a = data[s]["signal"].dropna().value_counts().sort_index()
        b = sh[s].dropna().value_counts().sort_index()
        assert (a == b).all()


def test_ftmo_check_returns_outcomes():
    data = _data({"es.f": 0.0008, "eurusd": 0.0006})
    res = T.ftmo_check(data, {}, "2008-01-01", "2009-12-31")
    assert len(res) == 24 and set(res["outcome"]) <= {"bestanden", "Regelbruch", "offen"}


def test_quality_check_flags_short_history():
    raw = {"eurusd": _market(0, 1, start="2010-01-04"), "gbpusd": _market(0, 2)}
    rows = {r.symbol: r for r in T.quality_check(raw, test_to="2012-12-31")}
    assert not rows["eurusd"].ok and rows["gbpusd"].ok
    assert rows["es.f"].reason == "keine Datei"


def test_source_csv_sets_series_kind(tmp_path):
    df = _market(0.0, 1)
    df.index.name = "Date"
    df.rename(columns=str.title).to_csv(tmp_path / "es_f_d.csv")
    pd.DataFrame([{"symbol": "es.f", "ticker": "^GSPC", "kind": "cash"}]).to_csv(tmp_path / "source.csv", index=False)
    tables, missing = T.load_folder(tmp_path)
    assert "es.f" in tables and T.series_kind("es.f", tables["es.f"]) == "cash"
    assert T.series_kind("es.f", tables["es.f"].loc[:"2010-01-01"]) == "cash"
    assert "eurusd" in missing


def test_repair_small_fixes_only_tiny_misses():
    df = pd.DataFrame({"open": [100.0, 100.0], "high": [101.0, 101.0], "low": [99.0, 99.0],
                       "close": [101.05, 103.0]}, index=pd.bdate_range("2020-01-01", periods=2))
    out, n = T.repair_small(df)
    assert n == 1 and out["high"].iloc[0] == 101.05 and out["high"].iloc[1] == 101.0


def test_costs_from_published_converts_and_drops_credits(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("symbol,spread_price,commission_usd_per_lot_side,commission_pct_side,lot_units,swap_type,swap_long,swap_short,sources,note\n"
                 "eurusd,0.0001,5,0,100000,price,-0.0001,0.00005,x,\n"
                 "zn.f,0.03,0,0,1,annual_pct,-6.5,0,x,\n", encoding="utf-8")
    tables = {"eurusd": pd.DataFrame({"close": [1.0]}), "zn.f": pd.DataFrame({"close": [100.0]})}
    c = T.costs_from_published(p, tables)
    assert c["eurusd"].spread_frac == pytest.approx(1e-4)
    assert c["eurusd"].commission_frac == pytest.approx(5e-5)
    assert c["eurusd"].swap_long_frac == pytest.approx(-1e-4) and c["eurusd"].swap_short_frac == 0.0
    assert c["zn.f"].swap_long_frac == pytest.approx(-0.065 / 360)


def test_excluded_market_fails_data_check():
    raw = {"ng.f": _market(0, 1)}
    rows = {r.symbol: r for r in T.quality_check(raw, test_to="2012-12-31")}
    assert not rows["ng.f"].ok and "ausgeschlossen" in rows["ng.f"].reason
