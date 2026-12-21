# SMC trading bot

Automated trading of one SMC setup (liquidity sweep, break of structure with
displacement, limit entry on the fair value gap) on XAUUSD, EURUSD and GBPUSD.

Planning documents:
- Strategy spec v1: https://claude.ai/artifact/C6pHqjAYg7HhGTgrUERG4C
- System and dashboard plan: https://claude.ai/artifact/RKTMsam2JXU1qyjkXZ4SKc

## Ground rules

- One strategy core for backtest, demo and live. No copies.
- Every timestamp inside the system is UTC. Broker time is converted once, on load (`smcbot/timeutil.py`).
- Only closed candles. No peeking into the future.
- Nothing trades with real money before the roadmap gates are passed.

## Status

Phase 1 (data and time zones): passed 18 Dec 2026. Data: HistData M1, 2019 to Nov 2026.

Phase 2 (strategy core and Setup Review): in progress.

| Part | File |
| --- | --- |
| Broker clock and time zones | `smcbot/timeutil.py` |
| Sessions and liquidity windows | `smcbot/sessions.py` |
| Instruments | `smcbot/data/instruments.py` |
| HistData import, local store | `smcbot/data/histdata.py`, `smcbot/data/store.py` |
| Resampling (M5, M15, H1, broker-aligned H4 and D1) | `smcbot/data/candles.py` |
| Data checks for gate 1 | `smcbot/data/quality.py`, `scripts/check_data.py` |
| News times for the news filter | `smcbot/data/news.py` |
| Swings, FVG, ATR, EMA | `smcbot/strategy/structure.py`, `smcbot/strategy/indicators.py` |
| Setup detector (sweep, BOS, FVG, order) | `smcbot/strategy/detector.py` |
| The 6 pre-defined runs | `smcbot/strategy/config.py` |
| Fills on M1, costs, risk manager, stats | `smcbot/backtest/` |
| Setup Review page | `smcbot/review/`, `scripts/find_setups.py`, `scripts/build_review_page.py` |

## How spec v1 is read in code

Spec v1.1 (19 Dec 2026): Nico chose two target changes because v1 gave only 78 filled trades in 2019-2023 (needs 150). Decided on trade counts only, before any profit figure was seen (`scripts/count_variants.py`). v1.1 gives 181.

Where the spec left room, the code makes one choice (also in the docstring of `detector.py`):

- Sweep: the breach candle or the next one closes back across the level. Max depth 1.5x M15 ATR.
- Each level is used once. A level already traded through before the session is spent.
- Until the BOS, the sweep extreme follows new extremes; a close beyond it cancels the setup.
- BOS: first candle within 8 candles that closes beyond the latest confirmed opposite swing with body > 1x ATR and an FVG >= 0.1x ATR around it. The order goes in at the close of the next candle, when the FVG is known.
- First target: nearest opposite liquidity at least 1.5R away (session ranges, previous day, unbroken M15 swings of the last day, and since v1.1 unbroken H1 swings of 5 days and last week's high/low). None: fixed 2R target (v1.1; spec v1 skipped the trade). Second target: the next level beyond; none means the runner goes to breakeven or the time exit.
- Fills: limit orders need a trade-through of one tick; stop wins if stop and target share a bar; no target on the fill bar.
- News: only the US jobs report until a calendar file `data/news/events.csv` exists.
- Spread filter: not testable on HistData (fixed spread); it lives in the live risk manager.

## Spec v3: diversified daily trend following (21 Dec 2026)

Spec (approved by Nico 21 Dec 2026): https://claude.ai/artifact/UmZ4vbVp1kanThoAQgFmNW
Rules: `smcbot/research/trend_v3.py` (docstring). Tests: `tests/test_trend_v3.py`.

Steps on the laptop:

```
# 1. Daily data from Yahoo Finance into data/daily/ (Stooq blocked by its hit limit, Nico chose Yahoo 21 Dec)
pip install yfinance
python scripts/download_yahoo.py
# 2. Measure broker costs in MT5 (FTMO Free Trial), writes data/costs_v3.csv
python scripts/measure_costs_mt5.py --commission-fx <USD/lot/side> --commission-metals <USD/lot/side>
# 3. Data check only (no profits): reports/v3_datenpruefung.md
python scripts/run_v3.py check-data
# 4. One-time test 2008-2023: reports/v3_schritt1.md
python scripts/run_v3.py step1 --confirm-once
# 5. Only if step 1 passed, one-time test 2024-2026
python scripts/run_v3.py step2 --confirm-once
```

How the spec is read in code where it left room:

- Daily bars only, so the -2% daily stop assumes the worst case: every market at its worst extreme at the same moment.
- "-8%: stop, Nico decides" is simulated as 21 trading days flat, then a restart with the peak reset. Every stop is listed in the report.
- Re-entry after an emergency stop: when the signal flips sign, or returns to full strength after being weaker.
- Futures roll gaps: an open more than 5 ATR from the previous close is a roll; earlier prices are shifted by the gap.
- P&L stays in each market's own currency (sizes are fractions of equity).
- Random benchmark: each market's own signal shifted by a random number of days (same turnover, unrelated timing).

## Run

```
pip install -r requirements.txt
python -m pytest
python scripts/check_data.py            # gate 1
python scripts/find_setups.py           # phase 2: setups 2019-2023, review sample
python scripts/build_review_page.py     # reports/setup_review.html
```
