"""Measure spreads and swaps of the spec v3 markets in the running MT5 terminal.

Usage (Windows, MT5 open and logged in, e.g. an FTMO Free Trial account):
    python scripts/measure_costs_mt5.py
    python scripts/measure_costs_mt5.py --list          # show all broker symbols

Writes data/costs_v3.csv (symbol, broker_symbol, spread_frac, commission_frac,
swap_long_frac, swap_short_frac). Spread = median of the M1 bar spreads of the
last 10 days (bars where the market was open). Swaps come from the symbol
settings. MT5 does not report commissions per symbol: pass them with
--commission-fx / --commission-metals (USD per lot per side) as the broker
publishes them; indices and commodities are assumed commission-free (spread only)
unless --commission-other is given.

Broker names: the first candidate that exists is used. Unknown ones are listed;
add them with --map stooq=BROKER, e.g. --map ng.f=NATGAS.cash
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.data.mt5_history import connect  # noqa: E402
from smcbot.research.trend_v3 import MARKETS  # noqa: E402

CANDIDATES = {
    "es.f": ["US500.cash", "US500", "SPX500", "US500Cash"],
    "nq.c": ["US100.cash", "US100", "NAS100", "USTEC"],
    "^dax": ["GER40.cash", "GER40", "DE40", "GER30"],
    "fx.c": ["EU50.cash", "EU50", "EUSTX50", "STOXX50"],
    "x.f": ["UK100.cash", "UK100", "FTSE100"],
    "^nkx": ["JP225.cash", "JP225", "JPN225", "NIKKEI225"],
    "zn.f": ["US10Y", "UST10Y", "USTN10Y", "T-NOTE"],
    "gg.f": ["BUND", "EURBUND", "DE10YB", "BUND.f"],
    "xauusd": ["XAUUSD"], "xagusd": ["XAGUSD"],
    "cl.f": ["USOIL.cash", "USOIL", "WTI", "XTIUSD", "SpotCrude"],
    "cb.f": ["UKOIL.cash", "UKOIL", "BRENT", "XBRUSD", "SpotBrent"],
    "ng.f": ["NATGAS.cash", "NATGAS", "XNGUSD", "NGAS"],
    "hg.f": ["COPPER", "XCUUSD", "COPPER.c", "HG"],
    "zw.f": ["WHEAT.c", "WHEAT", "Wheat"],
    "zc.f": ["CORN.c", "CORN", "Corn"],
    "kc.f": ["COFFEE.c", "COFFEE", "Coffee"],
}
FX = {"eurusd", "gbpusd", "usdjpy", "audusd", "usdcad", "usdchf", "eurjpy", "nzdusd"}


def main() -> None:
    import MetaTrader5 as mt5

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("data/costs_v3.csv"))
    ap.add_argument("--days", type=int, default=10)
    ap.add_argument("--commission-fx", type=float, default=0.0, help="USD per lot per side")
    ap.add_argument("--commission-metals", type=float, default=0.0, help="USD per lot per side")
    ap.add_argument("--commission-other", type=float, default=0.0, help="USD per lot per side")
    ap.add_argument("--map", nargs="*", default=[], help="stooq=BROKER")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    connect(mt5)
    if args.list:
        for s in mt5.symbols_get() or []:
            print(s.name)
        return
    acc = mt5.account_info()
    print(f"Konto: {acc.server if acc else '?'}")
    extra = dict(m.split("=", 1) for m in args.map)
    rows, missing = [], []
    for m in MARKETS:
        names = [extra[m.symbol]] if m.symbol in extra else CANDIDATES.get(m.symbol, [m.symbol.upper()])
        info = None
        for n in names:
            info = mt5.symbol_info(n)
            if info is not None:
                mt5.symbol_select(n, True)
                break
        if info is None:
            missing.append(m.symbol)
            continue
        end = datetime.now(timezone.utc)
        rates = mt5.copy_rates_range(info.name, mt5.TIMEFRAME_M1, end - timedelta(days=args.days), end)
        if rates is None or len(rates) == 0:
            print(f"{m.symbol}: keine M1-Daten für den Spread")
            missing.append(m.symbol)
            continue
        df = pd.DataFrame(rates)
        price = float(df["close"].median())
        spread_frac = float(np.median(df["spread"]) * info.point / price)
        # swaps -> fraction of notional per night
        def swap_frac(v: float) -> float:
            mode = info.swap_mode
            if mode == mt5.SYMBOL_SWAP_MODE_POINTS:
                return v * info.point / price
            if mode in (mt5.SYMBOL_SWAP_MODE_INTEREST_CURRENT, mt5.SYMBOL_SWAP_MODE_INTEREST_OPEN):
                return v / 100 / 360
            if mode == mt5.SYMBOL_SWAP_MODE_CURRENCY_SYMBOL:
                # money per lot in the base currency of the symbol (rare): per unit notional
                return v / (info.trade_contract_size * price)
            if mode in (mt5.SYMBOL_SWAP_MODE_CURRENCY_DEPOSIT, mt5.SYMBOL_SWAP_MODE_CURRENCY_MARGIN):
                # money per lot in account currency; assume USD account, notional in USD approx.
                return v / (info.trade_contract_size * price)
            print(f"{m.symbol}: Swap-Modus {mode} unbekannt, Swap = 0 gesetzt. BITTE PRÜFEN.")
            return 0.0
        if m.symbol in FX:
            comm = args.commission_fx
        elif m.symbol in ("xauusd", "xagusd"):
            comm = args.commission_metals
        else:
            comm = args.commission_other
        lot_notional = info.trade_contract_size * price
        if m.symbol in FX and m.symbol.endswith("usd"):
            lot_notional_usd = lot_notional               # quote currency is USD
        elif m.symbol in FX:
            lot_notional_usd = info.trade_contract_size   # base USD (or EUR for EURJPY, close enough)
        else:
            lot_notional_usd = lot_notional
        rows.append({"symbol": m.symbol, "broker_symbol": info.name, "spread_frac": spread_frac,
                     "commission_frac": comm / lot_notional_usd if lot_notional_usd else 0.0,
                     "swap_long_frac": swap_frac(info.swap_long), "swap_short_frac": swap_frac(info.swap_short)})
        r = rows[-1]
        print(f"{m.symbol:7s} -> {info.name:12s} Spread {r['spread_frac'] * 1e4:6.2f} bp, "
              f"Swap long {r['swap_long_frac'] * 1e4:+.2f} bp/Nacht, short {r['swap_short_frac'] * 1e4:+.2f} bp/Nacht")
    mt5.shutdown()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(args.out, index=False)
    print(f"\n{len(rows)} Märkte gespeichert in {args.out}")
    if missing:
        print("Nicht gefunden (mit --map nachtragen oder fehlt beim Broker): " + ", ".join(missing))


if __name__ == "__main__":
    main()
