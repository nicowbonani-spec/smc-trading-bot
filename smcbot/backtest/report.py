"""Statistics and the fixed pass criteria from spec v1."""
from __future__ import annotations

import numpy as np
import pandas as pd


def stats(r: pd.Series) -> dict:
    r = r.dropna()
    wins, losses = r[r > 0].sum(), -r[r < 0].sum()
    return {
        "trades": int(len(r)),
        "win_rate": float((r > 0).mean()) if len(r) else 0.0,
        "avg_r": float(r.mean()) if len(r) else 0.0,
        "total_r": float(r.sum()),
        "profit_factor": float(wins / losses) if losses > 0 else (float("inf") if wins > 0 else 0.0),
    }


def breakdown(taken: pd.DataFrame, by: str) -> pd.DataFrame:
    rows = {k: stats(g["r"]) for k, g in taken.groupby(by)}
    return pd.DataFrame(rows).T


def max_share_of_profit(taken: pd.DataFrame, by: str) -> float:
    total = taken["r"].sum()
    if total <= 0:
        return 1.0
    return float(taken.groupby(by)["r"].sum().max() / total)


def pass_check(taken: pd.DataFrame, taken_costs_x15: pd.DataFrame, max_dd_pct: float,
               random_pf: float | None = None) -> list[tuple[str, bool, str]]:
    s, s15 = stats(taken["r"]), stats(taken_costs_x15["r"])
    out = [
        ("Profit factor >= 1.3 after costs", s["profit_factor"] >= 1.3, f"{s['profit_factor']:.2f}"),
        ("Profit factor > 1.1 with costs x1.5", s15["profit_factor"] > 1.1, f"{s15['profit_factor']:.2f}"),
        ("At least 150 trades", s["trades"] >= 150, str(s["trades"])),
        ("Max drawdown < 10% at 0.5% risk", max_dd_pct < 10, f"{max_dd_pct:.1f}%"),
        ("No year > 50% of profit", max_share_of_profit(taken, "year") <= 0.5, f"{max_share_of_profit(taken, 'year'):.0%}"),
        ("No instrument > 50% of profit", max_share_of_profit(taken, "symbol") <= 0.5, f"{max_share_of_profit(taken, 'symbol'):.0%}"),
    ]
    if random_pf is not None:
        out.append(("Clearly better than random entries", s["profit_factor"] >= random_pf + 0.2,
                    f"{s['profit_factor']:.2f} vs {random_pf:.2f}"))
    return out
