"""Slow, volatility-targeted weekly trend system (research report step 4).

Rules fixed on 19 Dec 2026 BEFORE any data of the test period was loaded:

Universe (14): EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF XAUUSD XAGUSD WTIUSD
    SPXUSD GRXEUR UKXGBP JPXJPY AUXAUD (HistData names). A market takes part
    once it has 252 + 60 daily closes; a market without data is dropped.
Test period 2011-01-01 to 2018-12-31 (2009-2010 = warm-up only).
Daily close = 17:00 New York (broker day).
Signal every Friday close: mean of sign(return over 21, 63, 252 days).
Volatility: sqrt(EWMA of squared daily returns, centre of mass 60) * sqrt(261).
Sizing: weight = signal * (10% / sqrt(N active)) / sigma, |weight| <= 3.
    Portfolio vol from the 60-day covariance; if above 6% a year, scale all
    weights down to 6%. USD cap: FX risk (|w| * sigma) that is long USD, and
    separately short USD, at most 40% of total risk; scale that side down.
Execution: Monday 09:00 London (first M1 bar at or after), at ask for buys
    and bid for sells, plus slippage 0.5x spread. A weight changes only if it
    differs from its target by more than 25% of the target (or the sign flips,
    or the target is 0). No stop orders.
Costs: spread inside bid/ask, slippage, commission 3.5 USD per lot per side for
    FX and metals (none for index/oil CFDs), financing per night on |weight|:
    FX 0.5 bp, metals and oil 1.5 bp, indices 0.8 bp, Wednesdays x3.
Safety: equity <= peak - 6%: halve all weights until a new equity high.
    Equity <= start - 8%: the live bot would stop; reported as a flag.
Pass (fixed): net Sharpe >= 0.4 and > 0.2 at costs x1.5; max drawdown < 10%;
    positive net contribution in >= 60% of markets; Sharpe at least 0.2 above
    the median of 100 runs with random weekly signs (same sizes).
    Only then: ONE run on 2024-2026, which must be positive with DD < 10%.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time

import numpy as np
import pandas as pd

from ..data.candles import resample
from ..data.histdata import TYPICAL_SPREAD
from ..timeutil import LONDON, NEW_YORK

UNIVERSE = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "XAUUSD", "XAGUSD",
            "WTIUSD", "SPXUSD", "GRXEUR", "UKXGBP", "JPXJPY", "AUXAUD"]
FX = {"EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF"}
METALS_OIL = {"XAUUSD", "XAGUSD", "WTIUSD"}
LOT = {"XAUUSD": 100, "XAGUSD": 5000}
FIN_BP = {**{s: 0.5 for s in FX}, **{s: 1.5 for s in METALS_OIL}}
DEFAULT_FIN_BP = 0.8
USD_LONG_WHEN_LONG = {"USDJPY", "USDCAD", "USDCHF"}   # long the pair = long USD


@dataclass(frozen=True)
class TrendConfig:
    per_market_vol: float = 0.10
    portfolio_cap: float = 0.06
    max_weight: float = 3.0
    usd_cap: float = 0.40
    band: float = 0.25
    cov_days: int = 60
    ewma_com: int = 60
    lookbacks: tuple = (21, 63, 252)
    halve_dd: float = 0.06
    stop_dd: float = 0.08


def commission_frac(sym: str, price: float) -> float:
    """Commission per side as a fraction of notional."""
    if sym in FX:
        # 3.5 USD per 100k units of base; for USDxxx that is 3.5 USD on 100k USD
        return 3.5 / 100_000 if sym.startswith("USD") else 3.5 / (100_000 * price)
    if sym in ("XAUUSD", "XAGUSD"):
        return 3.5 / (LOT[sym] * price)
    return 0.0


def daily_table(sym: str, m1: pd.DataFrame) -> pd.DataFrame:
    """Per broker day: bid close, plus Monday 09:00 London execution bid/ask."""
    d1 = resample(m1, "D1")
    out = pd.DataFrame({"close": d1["close_bid"].to_numpy()},
                       index=pd.DatetimeIndex((d1.index.tz_convert(NEW_YORK) + pd.DateOffset(days=1)).date, name="day"))
    out = out[~out.index.duplicated(keep="last")]
    # Monday 09:00 London execution prices
    t = m1.index
    lon = t.tz_convert(LONDON)
    mask = (lon.weekday == 0) & (lon.time >= time(9, 0)) & (lon.time < time(12, 0))
    sub = m1[mask]
    first = sub.groupby(sub.index.tz_convert(LONDON).date).head(1)
    ex = pd.DataFrame({"exec_bid": first["open_bid"].to_numpy(), "exec_ask": first["open_ask"].to_numpy()},
                      index=pd.DatetimeIndex(first.index.tz_convert(LONDON).date, name="day"))
    out = out.join(ex, how="left")
    out.attrs["symbol"] = sym
    return out


def _signal(close: pd.Series, lookbacks) -> pd.Series:
    s = sum(np.sign(close / close.shift(lb) - 1) for lb in lookbacks) / len(lookbacks)
    return s


def backtest(tables: dict[str, pd.DataFrame], start, end, cfg: TrendConfig = TrendConfig(),
             cost_mult: float = 1.0, random_seed: int | None = None) -> dict:
    syms = [s for s in UNIVERSE if s in tables]
    close = pd.DataFrame({s: tables[s]["close"] for s in syms}).sort_index()
    close = close[~close.index.duplicated()]
    ex_bid = pd.DataFrame({s: tables[s]["exec_bid"] for s in syms}).reindex(close.index)
    ex_ask = pd.DataFrame({s: tables[s]["exec_ask"] for s in syms}).reindex(close.index)
    rets = close.pct_change(fill_method=None)
    sigma = np.sqrt((rets ** 2).ewm(com=cfg.ewma_com, min_periods=cfg.ewma_com).mean()) * np.sqrt(261)
    sig = pd.DataFrame({s: _signal(close[s], cfg.lookbacks) for s in syms})
    count = close.notna().cumsum()
    rng = np.random.default_rng(random_seed) if random_seed is not None else None

    days = close.index[(close.index >= pd.Timestamp(start)) & (close.index <= pd.Timestamp(end))]
    w = pd.Series(0.0, index=syms)
    equity, peak, start_eq = 1.0, 1.0, 1.0
    max_dd, halved, stop_flag = 0.0, False, False
    eq_curve, contrib = [], pd.Series(0.0, index=syms)
    target_next = None
    for d in days:
        i = close.index.get_loc(d)
        if i == 0:
            continue
        prev = close.index[i - 1]
        day_ret = pd.Series(0.0, index=syms)
        # Monday: execute the target computed on Friday
        if d.weekday() == 0 and target_next is not None:
            new_w = w.copy()
            for s in syms:
                tgt = target_next.get(s, 0.0)
                cur = w[s]
                change = (tgt == 0 and cur != 0) or (np.sign(tgt) != np.sign(cur)) or \
                         (tgt != 0 and abs(cur - tgt) > cfg.band * abs(tgt))
                if not change or np.isnan(ex_bid.at[d, s]) or np.isnan(close.at[prev, s]):
                    continue
                bid, ask = ex_bid.at[d, s], ex_ask.at[d, s]
                mid_bid = bid
                spread = ask - bid
                slip = 0.5 * spread * cost_mult
                # old weight earns prev close -> exec (bid), new weight exec -> close
                r1 = mid_bid / close.at[prev, s] - 1
                dw = tgt - cur
                fill = (ask + slip) if dw > 0 else (bid - slip)
                cost = abs(dw) * (abs(fill - bid) / bid + commission_frac(s, bid) * cost_mult)
                r2 = close.at[d, s] / bid - 1 if not np.isnan(close.at[d, s]) else 0.0
                day_ret[s] = cur * r1 + tgt * r2 - cost
                new_w[s] = tgt
            traded = new_w.index[new_w != w]
            for s in syms:
                if s not in traded and not np.isnan(rets.at[d, s]):
                    day_ret[s] = w[s] * rets.at[d, s]
            w = new_w
        else:
            r = rets.loc[d].fillna(0.0)
            day_ret = w * r
        # financing for the night(s) ending today
        nights = 3 if d.weekday() == 2 else 1   # Wednesday rollover counts 3
        fin = pd.Series({s: FIN_BP.get(s, DEFAULT_FIN_BP) for s in syms}) * 1e-4 * nights * cost_mult
        day_ret -= w.abs() * fin
        port = float(day_ret.sum())
        contrib += day_ret * equity
        equity *= 1 + port
        peak = max(peak, equity)
        dd = 1 - equity / peak
        max_dd = max(max_dd, dd)
        if equity <= start_eq * (1 - cfg.stop_dd):
            stop_flag = True
        if dd >= cfg.halve_dd:
            halved = True
        if equity >= peak:
            halved = False
        eq_curve.append((d, equity, port))
        # Friday close: compute next Monday's target
        if d.weekday() == 4:
            target_next = _targets(d, syms, sig, sigma, rets, count, cfg, rng)
            if halved:
                target_next = {k: v * 0.5 for k, v in target_next.items()}
    curve = pd.DataFrame(eq_curve, columns=["day", "equity", "ret"]).set_index("day")
    r = curve["ret"]
    sharpe = float(r.mean() / r.std() * np.sqrt(261)) if r.std() > 0 else 0.0
    yrs = (curve.index[-1] - curve.index[0]).days / 365.25 if len(curve) > 1 else 1
    by_year = curve.groupby(curve.index.year)["ret"].apply(lambda x: float((1 + x).prod() - 1))
    return {"sharpe": sharpe, "cagr": float(curve["equity"].iloc[-1] ** (1 / yrs) - 1), "max_dd": max_dd,
            "final": float(curve["equity"].iloc[-1]), "vol": float(r.std() * np.sqrt(261)),
            "stop_flag": stop_flag, "contrib": contrib, "by_year": by_year, "curve": curve,
            "markets": syms}


def _targets(d, syms, sig, sigma, rets, count, cfg, rng) -> dict:
    active = [s for s in syms if count.at[d, s] >= max(cfg.lookbacks) + cfg.cov_days
              and not np.isnan(sigma.at[d, s]) and sigma.at[d, s] > 0 and not np.isnan(sig.at[d, s])]
    if not active:
        return {s: 0.0 for s in syms}
    n = len(active)
    tv = cfg.per_market_vol / np.sqrt(n)
    w = {}
    for s in active:
        sg = sig.at[d, s]
        if rng is not None:
            sg = abs(sg) * rng.choice((-1.0, 1.0))
        w[s] = float(np.clip(sg * tv / sigma.at[d, s], -cfg.max_weight, cfg.max_weight))
    # USD cap
    risk = {s: abs(w[s]) * sigma.at[d, s] for s in active}
    total = sum(risk.values())
    if total > 0:
        for usd_dir in (1, -1):
            side = [s for s in active if s in FX and w[s] != 0 and
                    (np.sign(w[s]) * (1 if s in USD_LONG_WHEN_LONG else -1)) == usd_dir]
            r_side = sum(risk[s] for s in side)
            if r_side > cfg.usd_cap * total:
                k = cfg.usd_cap * total / r_side
                for s in side:
                    w[s] *= k
    # portfolio vol cap
    i = rets.index.get_loc(d)
    window = rets[active].iloc[max(0, i - cfg.cov_days + 1):i + 1].fillna(0.0)
    if len(window) >= 20:
        cov = window.cov().to_numpy() * 261
        vec = np.array([w[s] for s in active])
        pv = float(np.sqrt(max(vec @ cov @ vec, 0.0)))
        if pv > cfg.portfolio_cap:
            for s in active:
                w[s] *= cfg.portfolio_cap / pv
    return {s: w.get(s, 0.0) for s in syms}
