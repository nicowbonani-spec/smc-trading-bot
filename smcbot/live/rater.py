"""Rater: grades every setup A, B or C from fixed, logged factors.

Record only. The grade never filters a trade until the data shows that A
setups really do better than C setups (system plan). Each factor gives one
point; the points are stored so the grading can be checked later.
"""
from __future__ import annotations

from ..strategy.detector import Setup


def grade(s: Setup) -> tuple[str, dict]:
    a = s.atr or float("nan")
    depth = abs(s.extreme - s.level_price) / a
    fvg = abs(s.zone_top - s.zone_bottom) / a
    cost_share = s.spread / s.risk if s.risk else 1.0
    points = {
        "sweep_depth_ok": bool(0.2 <= depth <= 1.0),       # a clear but not too deep sweep
        "fvg_size_ok": bool(fvg >= 0.3),                   # a real imbalance
        "target_is_liquidity": s.target_kind == "liquidity",
        "low_cost_share": bool(cost_share <= 0.1),         # spread is at most 10% of the risk
    }
    total = sum(points.values())
    g = "A" if total >= 3 else "B" if total == 2 else "C"
    info = {k: v for k, v in points.items()}
    info.update(sweep_depth_atr=round(depth, 2), fvg_atr=round(fvg, 2), cost_share=round(cost_share, 3))
    return g, info
