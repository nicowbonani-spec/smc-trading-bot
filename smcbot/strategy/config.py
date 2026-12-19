"""Strategy settings. The defaults are the baseline from spec v1."""
from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class StrategyConfig:
    name: str = "baseline"
    bias: str = "none"            # none | h1_ema50 | h4_structure
    entry: str = "fvg_edge"       # fvg_edge | fvg_mid | order_block | sweep_close
    exit_style: str = "A"         # A: 50% at next liquidity + breakeven | B: fixed 2R

    swing_n_m15: int = 3
    atr_n: int = 14
    sweep_close_back_candles: int = 2     # breach candle + 1 more
    sweep_max_depth_atr: float = 1.5
    bos_within_candles: int = 8
    displacement_body_atr: float = 1.0
    fvg_min_atr: float = 0.1
    order_expiry_minutes: int = 60        # 12 M5 candles
    sl_buffer_atr: float = 0.2
    min_rr: float = 1.5
    fixed_rr: float = 2.0                 # exit style B
    target_swing_lookback: int = 96       # M15 candles (one day) of swings used as targets
    news_window_minutes: int = 15
    # Spec v1.1 (Nico, 19 Dec 2026, decided on trade counts only, before any profit test):
    target_pool: str = "extended"         # session | extended (adds H1 swings of 5 days, previous week H/L)
    target_fallback_rr: float | None = 2.0    # if no liquidity >= min_rr away, use this fixed R target
    h1_swing_n: int = 3
    h1_swing_lookback: int = 120          # H1 candles (5 days)
    # Redesign ideas (19 Dec 2026):
    structure_tf: str = "M15"             # M15 | H1: timeframe of swings, sweeps, BOS and ATR
    sessions: tuple = ("london", "new_york")   # london | new_york | day


BASELINE = StrategyConfig()

# Candidate fixes for the low trade count, compared by setup counts only.
SPEC_V1 = replace(BASELINE, name="spec_v1", target_pool="session", target_fallback_rr=None)
COUNT_VARIANTS = [
    SPEC_V1,
    replace(SPEC_V1, name="fix1_fallback_2r", target_fallback_rr=2.0),
    replace(SPEC_V1, name="fix2_extended_targets", target_pool="extended"),
    replace(BASELINE, name="fix1_and_fix2 (baseline v1.1)"),
]

# Spec v1: the baseline plus 5 variants, each changing one thing. 6 runs, no more.
RUNS = [
    BASELINE,
    replace(BASELINE, name="bias_h1_ema50", bias="h1_ema50"),
    replace(BASELINE, name="bias_h4_structure", bias="h4_structure"),
    replace(BASELINE, name="entry_fvg_mid", entry="fvg_mid"),
    replace(BASELINE, name="entry_order_block", entry="order_block"),
    replace(BASELINE, name="exit_fixed_2r", exit_style="B"),
]


# Spec v2 (19 Dec 2026, after phase 3 failed): v1.1 plus the H1 EMA50 bias as
# a fixed rule. Tested once, unchanged, on pairs whose data was never used.
SPEC_V2 = replace(BASELINE, name="spec_v2", bias="h1_ema50")


# Redesign ideas, fixed 19 Dec 2026 before any run (Nico: "test all 3").
# All start from v1.1 without bias; each changes one idea.
IDEAS = [
    # 1. Bigger timeframe: the same setup on H1, one window 07:00-17:00 London,
    #    levels = Asian range + previous day; orders live 4 hours.
    replace(BASELINE, name="idea1_h1_structure", structure_tf="H1", sessions=("day",),
            order_expiry_minutes=240),
    # 2. Fewer, stronger setups: London only, the breach candle itself must
    #    close back, displacement body > 1.5x ATR, FVG >= 0.3x ATR.
    replace(BASELINE, name="idea2_a_plus_london", sessions=("london",), sweep_close_back_candles=1,
            displacement_body_atr=1.5, fvg_min_atr=0.3),
    # 3. Sweep as the signal, different entry: enter right at the close of the
    #    candle that closes back (no BOS, no FVG); same stop and targets.
    replace(BASELINE, name="idea3_sweep_reversal", entry="sweep_close"),
]
