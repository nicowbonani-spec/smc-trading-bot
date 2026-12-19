"""Turn downloaded HistData zips into data/m1/{SYMBOL}/{YEAR}.parquet.

Put the zips in data/histdata/{SYMBOL}/ (any file names), then run:
    python scripts/import_histdata.py
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.data.histdata import read_zip  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--symbols", nargs="*", help="only these symbols (default: all folders)")
    args = ap.parse_args()
    src = args.data_dir / "histdata"
    for sym_dir in sorted(p for p in src.iterdir() if p.is_dir()):
        sym = sym_dir.name.upper()
        if args.symbols and sym not in {x.upper() for x in args.symbols}:
            continue
        frames = [read_zip(z, sym) for z in sorted(sym_dir.glob("*.zip"))]
        if not frames:
            print(f"{sym}: no zips")
            continue
        df = pd.concat(frames)
        df = df[~df.index.duplicated(keep="first")].sort_index()
        for year, part in df.groupby(df.index.year):
            out = args.data_dir / "m1" / sym / f"{year}.parquet"
            out.parent.mkdir(parents=True, exist_ok=True)
            part.to_parquet(out)
            print(f"{sym} {year}: {len(part):,} minutes, {part.index.min()} to {part.index.max()}")


if __name__ == "__main__":
    main()
