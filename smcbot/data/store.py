"""Load the local M1 history (data/m1/{SYMBOL}/{YEAR}.parquet)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd


def load_m1(symbol: str, start: str | None = None, end: str | None = None,
            data_dir: Path = Path("data")) -> pd.DataFrame:
    folder = data_dir / "m1" / symbol.upper()
    files = sorted(folder.glob("*.parquet"))
    if start:
        files = [f for f in files if int(f.stem) >= pd.Timestamp(start).year]
    if end:
        files = [f for f in files if int(f.stem) <= pd.Timestamp(end).year]
    if not files:
        raise FileNotFoundError(f"no M1 data in {folder}")
    df = pd.concat(pd.read_parquet(f) for f in files).sort_index()
    if start:
        df = df[df.index >= pd.Timestamp(start, tz="UTC")]
    if end:
        df = df[df.index < pd.Timestamp(end, tz="UTC")]
    return df
