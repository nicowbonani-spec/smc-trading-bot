"""Spec v3: diversified daily trend following with FTMO brakes.

Spec (approved by Nico on 21 Dec 2026): https://claude.ai/artifact/UmZ4vbVp1kanThoAQgFmNW
All rules below were fixed BEFORE any v3 data was loaded. Nothing here may be
tuned after a test run.

Data: Stooq daily CSVs (Date, Open, High, Low, Close[, Volume]), downloaded by
hand into data/stooq/. Prices are used in their own currency (no conversion of
P&L into USD; positions are sized as a fraction of equity, so this only shifts
P&L by the currency move of the market, which is small next to the trend move).

Signal (each market, at the daily close): mean of sign(close / close n days ago - 1)
    for n = 63, 126, 252. Values -1, -1/3, +1/3, +1.
Base size: 0.25% of equity per 1 ATR(20). Notional weight
    w = signal * mult * 0.0025 * close / ATR20, mult 0.5 for the half-risk markets.
Execution: target computed at the close, filled at the next day's open.
    A position changes only if the target differs from it by more than 10% of
    the larger of the two (or the sign flips, or the target is 0).
Emergency stop: 4 ATR from the best close since entry, moved only in the trade's
    favour, checked against the next day's open and low/high. After a stop the
    market stays flat until the signal flips sign or returns to full strength
    (|signal| = 1) after having been weaker.
Open risk cap: sum over markets of |w| * ATR / close <= 2% of equity; group
    risk <= 0.4% of equity. Above a cap, the positions concerned shrink in
    proportion.
Daily stop: if the day's loss (vs. the previous end-of-day equity) reaches 2%,
    everything is closed and the bot pauses until the next day. With daily bars
    the intraday path is unknown, so the worst case is assumed: every market at
    its worst extreme at the same moment. If the open already is below -2%, the
    exit is at the open.
Drawdown brake, from the highest end-of-day equity: -4% half size, -6% quarter
    size, -8% close everything and stop. Size steps back up only when the
    drawdown is back above the previous step. Backtest reading of "stop, Nico
    decides": flat for 21 trading days, then restart with the peak reset to the
    current equity. Every stop is listed in the report.
Costs (from the broker, see costs_from_csv): spread paid on every fill, commission
    per side, swap per calendar night on the open notional. Stress: all x1.5.
Roll gaps (futures series only): an open more than 5 ATR away from the previous
    close is treated as a contract roll; all earlier prices are shifted by the gap.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

LOOKBACKS = (63, 126, 252)
ATR_DAYS = 20
RISK_PER_ATR = 0.0025
STOP_ATR = 4.0
BAND = 0.10
OPEN_RISK_CAP = 0.02
GROUP_CAP = 0.004
DAILY_STOP = 0.02
DD_STEPS = ((0.04, 0.5), (0.06, 0.25))
DD_STOP = 0.08
STOP_PAUSE_DAYS = 21
ROLL_GAP_ATR = 5.0


@dataclass(frozen=True)
class Market:
    symbol: str      # Stooq symbol, lower case
    name: str
    group: str
    kind: str        # "cash" or "future"
    mult: float = 1.0


MARKETS: tuple[Market, ...] = (
    Market("es.f", "US500", "indices", "future"),
    Market("nq.c", "US100", "indices", "cash"),
    Market("^dax", "GER40", "indices", "cash"),
    Market("fx.c", "EU50", "indices", "cash"),
    Market("x.f", "UK100", "indices", "future"),
    Market("^nkx", "JP225", "indices", "cash", 0.5),
    Market("zn.f", "US10Y", "bonds", "future"),
    Market("gg.f", "BUND", "bonds", "future"),
    Market("xauusd", "XAUUSD", "metals", "cash"),
    Market("xagusd", "XAGUSD", "metals", "cash"),
    Market("cl.f", "WTI", "energy", "future", 0.5),
    Market("cb.f", "BRENT", "energy", "future", 0.5),
    Market("ng.f", "NATGAS", "energy", "future", 0.5),
    Market("hg.f", "COPPER", "agri_metals", "future"),
    Market("zw.f", "WHEAT", "agri_metals", "future"),
    Market("zc.f", "CORN", "agri_metals", "future"),
    Market("kc.f", "COFFEE", "agri_metals", "future"),
    Market("eurusd", "EURUSD", "fx", "cash"),
    Market("gbpusd", "GBPUSD", "fx", "cash"),
    Market("usdjpy", "USDJPY", "fx", "cash"),
    Market("audusd", "AUDUSD", "fx", "cash"),
    Market("usdcad", "USDCAD", "fx", "cash"),
    Market("usdchf", "USDCHF", "fx", "cash"),
    Market("eurjpy", "EURJPY", "fx", "cash"),
    Market("nzdusd", "NZDUSD", "fx", "cash"),
)
BY_SYMBOL = {m.symbol: m for m in MARKETS}

# Markets taken out by decision before any result (symbol -> reason, shown in the data check)
EXCLUDED = {
    "ng.f": "ausgeschlossen: Long-Swap 178% pro Jahr (Entscheid Nico, 21.12.2026)",
}


# ---------------------------------------------------------------- data

def symbol_from_filename(name: str) -> str:
    """'es_f_d.csv' -> 'es.f', '^dax_d.csv' -> '^dax', 'eurusd_d.csv' -> 'eurusd'."""
    stem = name.lower()
    for suffix in (".csv", ".txt"):
        stem = stem.removesuffix(suffix)
    stem = stem.removesuffix("_d")
    stem = stem.replace("%5e", "^")
    return stem.replace("_", ".")


def load_stooq_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    need = {"date", "open", "high", "low", "close"}
    if not need <= set(df.columns):
        raise ValueError(f"{path.name}: columns {list(df.columns)} - not a Stooq daily CSV")
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df[["open", "high", "low", "close"]].astype(float)


REPAIR_TOL = 0.001   # Nico, 21 Dec 2026: repair high/low misses up to 0.1% of price


def repair_small(df: pd.DataFrame, tol: float = REPAIR_TOL) -> tuple[pd.DataFrame, int]:
    """Widen high/low to contain open and close where they miss by at most tol.

    Rule change chosen by Nico on 21 Dec 2026, before any v3 result was seen:
    Yahoo daily bars often have a close a hair outside the high/low (rounding,
    different snapshot times). Larger misses stay and count as bad rows.
    """
    out = df.copy()
    top = out[["open", "close"]].max(axis=1)
    bot = out[["open", "close"]].min(axis=1)
    up = (top > out["high"]) & ((top - out["high"]) <= tol * top)
    dn = (bot < out["low"]) & ((out["low"] - bot) <= tol * bot)
    out.loc[up, "high"] = top[up]
    out.loc[dn, "low"] = bot[dn]
    out.attrs = dict(df.attrs, repaired=int((up | dn).sum()))
    return out, int((up | dn).sum())


def series_kind(symbol: str, df: pd.DataFrame) -> str:
    """'future' (continuous futures, may have roll gaps) or 'cash'. A data folder's
    source.csv overrides the default from MARKETS (e.g. Yahoo has cash ^GSPC)."""
    return df.attrs.get("kind", BY_SYMBOL[symbol].kind)


def load_folder(folder: Path) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Load every spec market found in folder. Returns (tables, missing symbols).

    Files: <symbol>_d.csv in Stooq format (Date, Open, High, Low, Close).
    Optional source.csv (symbol, ticker, kind) names the source series per market.
    """
    kinds = {}
    src = folder / "source.csv"
    if src.exists():
        kinds = {r.symbol: r.kind for r in pd.read_csv(src).itertuples()}
    found = {}
    for p in sorted(folder.glob("*_d.csv")):
        sym = symbol_from_filename(p.name)
        if sym in BY_SYMBOL:
            found[sym], _ = repair_small(load_stooq_csv(p))
            if sym in kinds:
                found[sym].attrs["kind"] = kinds[sym]
    missing = [m.symbol for m in MARKETS if m.symbol not in found]
    return found, missing


def atr(df: pd.DataFrame, n: int = ATR_DAYS) -> pd.Series:
    prev = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=n).mean()


def remove_roll_gaps(df: pd.DataFrame) -> tuple[pd.DataFrame, list[pd.Timestamp]]:
    """Back-adjust a continuous futures series at opens > 5 ATR from the prior close."""
    out = df.copy()
    a = atr(df).shift(1)
    gap = df["open"] - df["close"].shift(1)
    rolls = list(df.index[(gap.abs() > ROLL_GAP_ATR * a) & a.notna()])
    for d in rolls:
        g = out.at[d, "open"] - out["close"].shift(1).at[d]
        before = out.index < d
        out.loc[before, ["open", "high", "low", "close"]] += g
    return out, rolls


@dataclass
class QualityRow:
    symbol: str
    first: pd.Timestamp | None
    coverage: float
    rolls: int
    bad_rows: int
    ok: bool
    reason: str


def quality_check(tables: dict[str, pd.DataFrame], need_from: str = "2007-01-01",
                  test_from: str = "2008-01-01", test_to: str = "2023-12-31",
                  min_coverage: float = 0.95, max_rolls_per_year: float = 6.0) -> list[QualityRow]:
    """Data-quality gate, run before any result is computed. Looks at data only.

    A market is dropped if its data starts after need_from (one year of warm-up),
    if it has fewer than 95% of weekdays in the test window, if high/low are
    inconsistent on more than 0.5% of rows, or if more than 6 roll gaps a year
    are found (then the 'rolls' are really noise or bad prints).
    """
    rows = []
    wd = pd.bdate_range(test_from, test_to)
    years = len(wd) / 261
    for m in MARKETS:
        df = tables.get(m.symbol)
        if df is None:
            rows.append(QualityRow(m.symbol, None, 0.0, 0, 0, False, "keine Datei"))
            continue
        first = df.index.min()
        win = df.loc[test_from:test_to]
        cov = len(win.index.intersection(wd)) / len(wd)
        bad = int(((win["high"] < win[["open", "close"]].max(axis=1)) |
                   (win["low"] > win[["open", "close"]].min(axis=1)) | (win["low"] <= 0)).sum())
        rolls = len(remove_roll_gaps(win)[1]) if series_kind(m.symbol, df) == "future" else 0
        reason = [EXCLUDED[m.symbol]] if m.symbol in EXCLUDED else []
        if first > pd.Timestamp(need_from):
            reason.append(f"Daten erst ab {first.date()}")
        if cov < min_coverage:
            reason.append(f"nur {cov:.0%} der Handelstage")
        if bad > 0.005 * max(len(win), 1):
            reason.append(f"{bad} fehlerhafte Zeilen")
        if rolls > max_rolls_per_year * years:
            reason.append(f"{rolls} Roll-Lücken")
        rows.append(QualityRow(m.symbol, first, cov, rolls, bad, not reason, ", ".join(reason) or "ok"))
    return rows


def prepare(tables: dict[str, pd.DataFrame], keep: list[str]) -> dict[str, pd.DataFrame]:
    """Roll-adjust futures and add ATR and signal columns."""
    out = {}
    for s in keep:
        df = tables[s]
        if series_kind(s, df) == "future":
            df, _ = remove_roll_gaps(df)
        df = df.copy()
        df["atr"] = atr(df)
        c = df["close"]
        df["signal"] = sum(np.sign(c / c.shift(n) - 1) for n in LOOKBACKS) / len(LOOKBACKS)
        out[s] = df
    return out


# ---------------------------------------------------------------- costs

@dataclass(frozen=True)
class Cost:
    spread_frac: float          # full spread as a fraction of price
    commission_frac: float = 0.0  # per side, fraction of notional
    swap_long_frac: float = 0.0   # per night, fraction of notional (negative = you pay)
    swap_short_frac: float = 0.0


def costs_from_csv(path: Path) -> dict[str, Cost]:
    """Broker costs file: symbol,spread_frac,commission_frac,swap_long_frac,swap_short_frac."""
    df = pd.read_csv(path)
    return {r.symbol.lower(): Cost(float(r.spread_frac), float(r.commission_frac),
                                   float(r.swap_long_frac), float(r.swap_short_frac)) for r in df.itertuples()}


def costs_from_published(path: Path, tables: dict[str, pd.DataFrame]) -> dict[str, Cost]:
    """Published broker costs (Nico, 21 Dec 2026: no broker account; take the worse
    of FTMO / IC Markets / Pepperstone per market) -> Cost fractions.

    Columns: symbol, spread_price (price units), commission_usd_per_lot_side,
    commission_pct_side, lot_units, swap_type ('price' = price units per unit per
    night, 'annual_pct' = % a year on notional / 360), swap_long, swap_short.
    Prices for the conversion: the last close of each market's data. Swap credits
    are set to 0 (conservative: today's credits did not exist in every year).
    """
    df = pd.read_csv(path)
    eurusd = float(tables["eurusd"]["close"].iloc[-1]) if "eurusd" in tables else 1.07
    out = {}
    for r in df.itertuples():
        sym = r.symbol.lower()
        if sym not in tables:
            continue
        px = float(tables[sym]["close"].iloc[-1])
        if r.swap_type == "price":
            sl, ss = r.swap_long / px, r.swap_short / px
        else:
            sl, ss = r.swap_long / 100 / 360, r.swap_short / 100 / 360
        if sym.endswith("usd"):
            lot_usd = r.lot_units * px
        elif sym.startswith("usd"):
            lot_usd = r.lot_units
        elif sym == "eurjpy":
            lot_usd = r.lot_units * eurusd
        else:
            lot_usd = r.lot_units * px
        comm = (r.commission_usd_per_lot_side / lot_usd if lot_usd else 0.0) + r.commission_pct_side / 100
        out[sym] = Cost(float(r.spread_price) / px, float(comm), min(float(sl), 0.0), min(float(ss), 0.0))
    return out


# ---------------------------------------------------------------- engine

@dataclass
class RunResult:
    curve: pd.DataFrame                 # day, equity, ret
    trades: pd.DataFrame                # symbol, entry, exit, pnl (fraction of start equity)
    contrib: pd.Series                  # P&L per market, fraction of start equity
    events: list = field(default_factory=list)   # (day, kind, value)

    @property
    def returns(self) -> pd.Series:
        return self.curve["ret"]


def _group_scale(risk: dict[str, float]) -> dict[str, float]:
    k = {s: 1.0 for s in risk}
    groups: dict[str, list[str]] = {}
    for s in risk:
        groups.setdefault(BY_SYMBOL[s].group, []).append(s)
    for g, ss in groups.items():
        r = sum(risk[s] for s in ss)
        if r > GROUP_CAP:
            for s in ss:
                k[s] = GROUP_CAP / r
    total = sum(risk[s] * k[s] for s in risk)
    if total > OPEN_RISK_CAP:
        for s in risk:
            k[s] *= OPEN_RISK_CAP / total
    return k


def _align(data: dict[str, pd.DataFrame], start: str, end: str, signal_override=None):
    syms = sorted(data)
    days = pd.DatetimeIndex(sorted(set().union(*[data[s].loc[start:end].index for s in syms])))
    def grid(col, src=None):
        return np.column_stack([(src[s] if src is not None else data[s][col]).reindex(days).to_numpy(dtype=float)
                                for s in syms])
    arr = {c: grid(c) for c in ("open", "high", "low", "close", "atr")}
    arr["signal"] = grid("signal", signal_override)
    return syms, days, arr


def _dd_scale(dd: float) -> float:
    k = 1.0
    for lvl, f in DD_STEPS:
        if dd >= lvl:
            k = f
    return k


def run(data: dict[str, pd.DataFrame], costs: dict[str, Cost], start: str, end: str,
        cost_mult: float = 1.0, signal_override: dict[str, pd.Series] | None = None,
        ftmo: tuple[float, float, float] | None = None) -> RunResult:
    """Simulate spec v3 day by day.

    signal_override: replaces the trend signal (random and buy-and-hold benchmarks).
    ftmo: (target, daily_loss, max_loss) as fractions of the initial balance. The run
        ends at the first day equity >= 1 + target, or the first FTMO breach:
        day loss vs. previous end-of-day equity >= daily_loss, or equity below the
        highest end-of-day equity minus max_loss (trailing, FTMO 1-Step).
    """
    syms, days, A = _align(data, start, end, signal_override)
    n = len(syms)
    O, H, L, C, ATR, SIG = A["open"], A["high"], A["low"], A["close"], A["atr"], A["signal"]
    mult = np.array([BY_SYMBOL[s].mult for s in syms])
    group = [BY_SYMBOL[s].group for s in syms]
    cst = [costs.get(s, Cost(0.0)) for s in syms]
    fee_rate = np.array([(c.spread_frac / 2 + c.commission_frac) * cost_mult for c in cst])
    sw_long = np.array([c.swap_long_frac * (cost_mult if c.swap_long_frac < 0 else 1) for c in cst])
    sw_short = np.array([c.swap_short_frac * (cost_mult if c.swap_short_frac < 0 else 1) for c in cst])

    pos = np.zeros(n)                     # units; P&L = units * price change, in equity fractions
    target = np.zeros(n)
    best = np.full(n, np.nan)
    stop_lvl = np.full(n, np.nan)
    blocked = np.zeros(n)
    weak_seen = np.zeros(n, dtype=bool)
    last_close = np.full(n, np.nan)
    last_atr = np.full(n, np.nan)
    last_day = [None] * n
    entry_day = [None] * n
    trade_pnl = np.zeros(n)
    contrib = np.zeros(n)

    equity, peak, pause = 1.0, 1.0, 0
    hwm = 1.0
    curve, trades, events = [], [], []

    for t, d in enumerate(days):
        live = ~np.isnan(C[t])
        pnl = np.zeros(n)
        eq0 = equity

        def fill(i, new_units, price):
            dq = new_units - pos[i]
            fee = abs(dq) * price * fee_rate[i]
            pnl[i] -= fee
            trade_pnl[i] -= fee
            old = pos[i]
            if old != 0 and (new_units == 0 or np.sign(new_units) != np.sign(old)):
                trades.append((syms[i], entry_day[i], d, trade_pnl[i]))
                entry_day[i] = None
                trade_pnl[i] = 0.0
                best[i] = stop_lvl[i] = np.nan
            if new_units != 0 and (old == 0 or np.sign(new_units) != np.sign(old)):
                entry_day[i] = d
                best[i] = price
                stop_lvl[i] = price - np.sign(new_units) * STOP_ATR * last_atr[i]
            pos[i] = new_units

        def move(i, frm, to):
            m = pos[i] * (to - frm)
            pnl[i] += m
            trade_pnl[i] += m

        # 1) open: gap since the last close, then the daily-stop check on the gap
        idx = np.flatnonzero(live)
        for i in idx:
            if pos[i] != 0 and not np.isnan(last_close[i]):
                move(i, last_close[i], O[t, i])
        day_stopped = False
        if pnl.sum() <= -DAILY_STOP * eq0:
            for i in idx:
                if pos[i] != 0:
                    fill(i, 0.0, O[t, i])
            events.append((d, "Tagesstopp (Gap)", pnl.sum() / eq0))
            day_stopped = True
        elif pause == 0:
            for i in idx:
                tgt, cur = target[i], pos[i]
                big = max(abs(tgt), abs(cur))
                if (tgt == 0 and cur != 0) or (tgt != 0 and np.sign(tgt) != np.sign(cur)) or \
                        (big > 0 and abs(tgt - cur) > BAND * big):
                    fill(i, tgt, O[t, i])

        # 2) intraday: emergency stops, then the worst-case daily stop
        if not day_stopped:
            for i in idx:
                q = pos[i]
                if q == 0 or np.isnan(stop_lvl[i]):
                    continue
                lvl = stop_lvl[i]
                if (q > 0 and L[t, i] <= lvl) or (q < 0 and H[t, i] >= lvl):
                    px = min(O[t, i], lvl) if q > 0 else max(O[t, i], lvl)
                    move(i, O[t, i], px)
                    blocked[i] = np.sign(q)
                    weak_seen[i] = False
                    fill(i, 0.0, px)
                    events.append((d, f"Notfall-Stop {BY_SYMBOL[syms[i]].name}", 0.0))
            already = pnl.sum()
            path = sum(pos[i] * ((L[t, i] if pos[i] > 0 else H[t, i]) - O[t, i]) for i in idx if pos[i] != 0)
            if already + path <= -DAILY_STOP * eq0 and path < 0:
                f = min(max((-DAILY_STOP * eq0 - already) / path, 0.0), 1.0)
                for i in idx:
                    q = pos[i]
                    if q == 0:
                        continue
                    ext = L[t, i] if q > 0 else H[t, i]
                    px = O[t, i] + f * (ext - O[t, i])
                    move(i, O[t, i], px)
                    fill(i, 0.0, px)
                events.append((d, "Tagesstopp -2%", pnl.sum() / eq0))
                day_stopped = True

        # 3) close: mark to market and swaps
        for i in idx:
            q = pos[i]
            if q != 0:
                move(i, O[t, i], C[t, i])
                nights = (d - last_day[i]).days if last_day[i] is not None else 1
                sw = abs(q) * C[t, i] * (sw_long[i] if q > 0 else sw_short[i]) * nights
                pnl[i] += sw
                trade_pnl[i] += sw
            last_close[i] = C[t, i]
            last_atr[i] = ATR[t, i]
            last_day[i] = d

        # 4) drawdown brake (from the highest end-of-day equity)
        peak = max(peak, eq0 + pnl.sum())
        if pause > 0:
            pause -= 1
            if pause == 0:
                peak = eq0 + pnl.sum()
        dd = 1 - (eq0 + pnl.sum()) / peak
        dd_k = 0.0 if pause > 0 else _dd_scale(dd)
        if pause == 0 and dd >= DD_STOP:
            for i in idx:
                if pos[i] != 0:
                    fill(i, 0.0, C[t, i])
            events.append((d, "Drawdown -8%: Stopp", -dd))
            pause = STOP_PAUSE_DAYS
            dd_k = 0.0

        day = pnl.sum()
        contrib += pnl
        equity = eq0 + day
        curve.append((d, equity, day / eq0))

        if ftmo is not None:
            tgt_up, daily, max_loss = ftmo
            if day <= -daily:
                events.append((d, "FTMO Regelbruch Tagesverlust", day))
                break
            if equity < max(hwm, 1.0) - max_loss:
                events.append((d, "FTMO Regelbruch Maximalverlust", equity - hwm))
                break
            hwm = max(hwm, equity)
            if equity >= 1 + tgt_up:
                events.append((d, "FTMO Ziel erreicht", equity - 1))
                break

        # 5) targets for tomorrow
        if dd_k == 0.0:
            target = np.where(live, 0.0, pos)
            continue
        raw = pos.copy()            # markets without a bar today keep their position
        risk = {}
        for i in idx:
            sg, a = SIG[t, i], ATR[t, i]
            if np.isnan(sg) or np.isnan(a) or a <= 0:
                raw[i] = 0.0
                continue
            if blocked[i] != 0:
                if np.sign(sg) != blocked[i]:
                    blocked[i] = 0.0
                elif abs(sg) < 1:
                    weak_seen[i] = True
                elif weak_seen[i]:
                    blocked[i] = 0.0
                if blocked[i] != 0:
                    raw[i] = 0.0
                    continue
            raw[i] = sg * mult[i] * RISK_PER_ATR * equity / a
            risk[syms[i]] = abs(raw[i]) * a / equity
            if pos[i] != 0 and not np.isnan(best[i]):
                c = C[t, i]
                if pos[i] > 0:
                    best[i] = max(best[i], c)
                    stop_lvl[i] = max(stop_lvl[i], best[i] - STOP_ATR * a)
                else:
                    best[i] = min(best[i], c)
                    stop_lvl[i] = min(stop_lvl[i], best[i] + STOP_ATR * a)
        k = _group_scale(risk) if risk else {}
        target = np.array([raw[i] * k.get(syms[i], 1.0) * (dd_k if syms[i] in risk else 1.0) for i in range(n)])

    for i in range(n):
        if entry_day[i] is not None:
            trades.append((syms[i], entry_day[i], curve[-1][0], trade_pnl[i]))
    cv = pd.DataFrame(curve, columns=["day", "equity", "ret"]).set_index("day")
    tr = pd.DataFrame(trades, columns=["symbol", "entry", "exit", "pnl"])
    return RunResult(cv, tr, pd.Series(contrib, index=syms), events)


# ---------------------------------------------------------------- statistics

def stats(r: RunResult) -> dict:
    ret = r.returns
    eq = r.curve["equity"]
    sharpe = float(ret.mean() / ret.std() * np.sqrt(252)) if ret.std() > 0 else 0.0
    yrs = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    wins = r.trades["pnl"][r.trades["pnl"] > 0].sum()
    losses = -r.trades["pnl"][r.trades["pnl"] < 0].sum()
    pf = float(wins / losses) if losses > 0 else float("inf")
    peak = eq.cummax()
    by_year = r.curve.groupby(r.curve.index.year)["ret"].apply(lambda x: float((1 + x).prod() - 1))
    pnl_year = r.curve["equity"].diff().fillna(r.curve["equity"].iloc[0] - 1)
    pnl_year = pnl_year.groupby(r.curve.index.year).sum()
    total = float(eq.iloc[-1] - 1)
    return {
        "sharpe": sharpe, "pf": pf, "cagr": float(eq.iloc[-1] ** (1 / yrs) - 1),
        "vol": float(ret.std() * np.sqrt(252)), "max_dd": float((1 - eq / peak).max()),
        "final": float(eq.iloc[-1]), "trades": len(r.trades),
        "win_rate": float((r.trades["pnl"] > 0).mean()) if len(r.trades) else 0.0,
        "by_year": by_year,
        "max_market_share": float(r.contrib.max() / total) if total > 0 else float("nan"),
        "max_year_share": float(pnl_year.max() / total) if total > 0 else float("nan"),
    }


def shifted_signals(data: dict[str, pd.DataFrame], seed: int) -> dict[str, pd.Series]:
    """Random benchmark: each market's own signal, shifted by a random number of
    days (circularly). Same turnover and holding times, but timing unrelated to price."""
    rng = np.random.default_rng(seed)
    out = {}
    for s, df in data.items():
        v = df["signal"].to_numpy()
        ok = ~np.isnan(v)
        vals = v[ok]
        k = int(rng.integers(252, max(len(vals) - 252, 253)))
        v2 = v.copy()
        v2[ok] = np.roll(vals, k)
        out[s] = pd.Series(v2, index=df.index)
    return out


def long_only_signals(data: dict[str, pd.DataFrame]) -> dict[str, pd.Series]:
    return {s: df["signal"].notna().astype(float).where(df["signal"].notna()) for s, df in data.items()}


def ftmo_check(data, costs, start: str, end: str, cost_mult: float = 1.5,
               target: float = 0.10, daily: float = 0.03, max_loss: float = 0.10) -> pd.DataFrame:
    """Start a fresh account on the first trading day of every month.

    Rules (FTMO 1-Step, checked 21 Dec 2026): daily loss 3% of the initial balance
    against the previous day's end-of-day equity; max loss 10% of the initial
    balance below the highest end-of-day balance (trailing). Each start runs until
    +10% (passed), a breach, or the end of the window (open). With daily bars the
    daily loss is checked on realised day P&L; the -2% daily stop caps intraday
    losses except for gaps, which do show up in the day P&L.
    """
    days = pd.DatetimeIndex(sorted(set().union(*[df.loc[start:end].index for df in data.values()])))
    starts = days.to_series().groupby([days.year, days.month]).min()
    rows = []
    for st in starts:
        r = run(data, costs, str(st.date()), end, cost_mult, ftmo=(target, daily, max_loss))
        last = r.events[-1] if r.events else None
        if last and last[1].startswith("FTMO Regelbruch"):
            outcome = "Regelbruch"
        elif last and last[1] == "FTMO Ziel erreicht":
            outcome = "bestanden"
        else:
            outcome = "offen"
        when = r.curve.index[-1]
        rows.append((st, outcome, when, (when - st).days))
    return pd.DataFrame(rows, columns=["start", "outcome", "day", "days"])
