"""Gate 1 data checks: gaps per symbol and year, and NFP time alignment.

Usage:
    python scripts/check_data.py --data-dir data --report reports/data_quality.md
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.data.quality import gap_report, nfp_alignment  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--report", type=Path, default=Path("reports/data_quality.md"))
    args = ap.parse_args()

    lines = ["# Data quality report", "", "| Symbol | Year | Coverage | Missing min | Gaps > 60 min (excl. holidays) | Result |",
             "| --- | --- | --- | --- | --- | --- |"]
    all_ok = True
    for sym_dir in sorted((args.data_dir / "m1").iterdir()):
        for f in sorted(sym_dir.glob("*.parquet")):
            m1 = pd.read_parquet(f)
            rep = gap_report(m1, sym_dir.name)
            big = rep.big_gaps()
            if rep.passed():
                result = "clean"
            elif rep.usable_with_mask():
                result = "use with gap mask"
            else:
                result = "FAIL"
                all_ok = False
            lines.append(f"| {sym_dir.name} | {f.stem} | {rep.coverage:.2%} | {rep.missing_minutes:,} | "
                         f"{len(big)} | {result} |")
            for start, mins in big[:5]:
                lines.append(f"|  |  | gap at {start:%Y-%m-%d %H:%M} UTC | {mins} min |  |  |")

    eur = args.data_dir / "m1" / "EURUSD"
    if eur.exists():
        m1 = pd.concat(pd.read_parquet(f) for f in sorted(eur.glob("*.parquet")))
        rep = nfp_alignment(m1, m1.index.min().date(), m1.index.max().date())
        all_ok &= rep.passed()
        lines += ["", "## Time zone check (US jobs report days)", "",
                  f"Biggest EURUSD minute started at 08:30 New York on {rep.days_at_0830} of {rep.days_checked} "
                  f"first Fridays ({rep.hit_rate:.0%}). Result: {'pass' if rep.passed() else 'FAIL'}.", ""]
        if rep.misses:
            lines.append("Days where the peak was elsewhere (often holidays or a moved release): "
                         + ", ".join(f"{d} {t}" for d, t in rep.misses[:20]))

    lines += ["", f"**Gate 1: {'PASSED' if all_ok else 'NOT PASSED'}**"]
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
