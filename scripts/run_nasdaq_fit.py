"""Report for the two Nasdaq experiments (smcbot/research/nasdaq_fit.py and nasdaq_ride.py).

    python scripts/fetch_histdata.py --symbols NSXUSD --start-year 2019 --end-year 2023
    python scripts/run_nasdaq_fit.py                       # the years it was fitted on
    python scripts/run_nasdaq_fit.py --start 2011 --end 2018 --cost-mult 0.4

The index stood at about 40% of its 2019-2023 level in 2011-2018, so 2 points of
spread would be unfairly expensive there; --cost-mult 0.4 keeps it equal in percent.
--strategy ride already charges costs as a share of the price:

    python scripts/run_nasdaq_fit.py --strategy ride --start 2011 --end 2023
2024 and later are the final test, approved by Nico on 21 Dec 2026 for "ride" only,
once and with unchanged rules (2023 is loaded only to warm up the averages):

    python scripts/run_nasdaq_fit.py --strategy ride --final-test
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from smcbot.data import histdata  # noqa: E402
from smcbot.research import nasdaq_fit as nf  # noqa: E402
from smcbot.research import nasdaq_ride  # noqa: E402


def line(name: str, r: np.ndarray) -> str:
    pf = r[r > 0].sum() / -r[r < 0].sum()
    return f"{name}: {len(r)} trades, win rate {np.mean(r > 0):.0%}, PF {pf:.2f}, {r.sum():+.1f}R"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", choices=["fit", "ride"], default="fit")
    ap.add_argument("--start", type=int, default=2019)
    ap.add_argument("--end", type=int, default=2023)
    ap.add_argument("--cost-mult", type=float, default=1.0)
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--final-test", action="store_true")
    args = ap.parse_args()
    if args.final_test and args.strategy != "ride":
        ap.error("the final test was approved for --strategy ride only")
    if args.end > 2023:
        ap.error("2024 and later are reserved for --final-test")
    if args.final_test:
        args.start, args.end = 2023, 2026

    histdata.TYPICAL_SPREAD.setdefault("NSXUSD", nf.SPREAD)
    folder = args.data_dir / "histdata" / "NSXUSD"
    files = [f for y in range(args.start, args.end + 1) for f in sorted(folder.glob(f"HISTDATA_ASCII_NSXUSD_M1_{y}*.zip"))]
    m1 = pd.concat(histdata.read_zip(f, "NSXUSD") for f in files).sort_index()
    mk = nf.Market(m1[~m1.index.duplicated()])
    if args.strategy == "fit":
        print("CURVE-FITTED ON 2019-2023, not evidence of an edge")
        parts = {"A breakout day": nf.breakout_days(mk, args.cost_mult), "B buy the dip": nf.buy_the_dip(mk, args.cost_mult)}
        days = nf.ftmo_days(mk, sum(parts.values(), []))
    else:
        print("FINAL TEST 2024-2026" if args.final_test else "PICKED ON 2011-2023, not a test")
        trades = nasdaq_ride.ride_to_close(mk, args.cost_mult)
        days = nf.ftmo_days(mk, trades, nasdaq_ride.RISK)
        if args.final_test:
            trades = [t for t in trades if mk.times[t.entry_i].year >= 2024]
            days = nf.ftmo_days(mk, trades, nasdaq_ride.RISK).loc["2024":]
        parts = {"Ride to the close": trades}
    for name, ts in parts.items():
        print(line(name, np.array([t.r for t in ts])))

    equity = days["pnl"].cumsum()
    print("Per year, %:", days["pnl"].groupby(days.index.year).sum().round(1).to_dict())
    print(f"Total {equity.iloc[-1]:+.1f}%, max drawdown {(equity.cummax().clip(lower=0) - equity).max():.1f}%, "
          f"worst day {days['low'].min():.2f}%")
    mondays = [i for i, d in enumerate(days.index) if d.dayofweek == 0 and i >= 20]
    print("FTMO 1-Step, started every Monday:", dict(Counter(nf.challenge(days.iloc[i:])[0] for i in mondays)))


if __name__ == "__main__":
    main()
