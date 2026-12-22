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

## Demo learning project (from 21 Dec 2026)

Spec v1.1 failed the profit tests, but Nico decided to run it on a demo account
anyway, as a learning project: build the live bots and the dashboard, collect
real spreads, then look for better strategies. Plan:
https://claude.ai/artifact/K5gr9i4Bh6DaEBxSP3kFdh

Step 1 (no broker needed):

| Part | File |
| --- | --- |
| SQLite journal (events, setups, trades, heartbeats, kill switch) | `smcbot/live/db.py` |
| Scanner: the backtest Detector after every closed M15 candle | `smcbot/live/scanner.py` |
| Rater: grade A/B/C, record only | `smcbot/live/rater.py` |
| Risk manager: spec v1 rules, pending orders count as open risk, kill switch | `smcbot/live/risk.py` |
| Replay: old data through the live pipeline, paper fills, gate check | `smcbot/live/replay.py`, `scripts/run_replay.py` |
| Dashboard (German, login, demo banner) | `smcbot/dashboard/`, `scripts/run_dashboard.py` |

```
pip install -r requirements.txt
python scripts/run_replay.py               # gate: replay setups 2023 = backtest setups 2023
python scripts/make_password_hash.py       # once: dashboard password into .env
python scripts/run_dashboard.py            # http://127.0.0.1:8050
```

Step 2 (paper account with live prices, Nico 21 Dec 2026: no broker demo for now):

| Part | File |
| --- | --- |
| Price feeds: MT5 terminal (prices only) or stored bars | `smcbot/live/feed.py` |
| Paper executor: backtest fill model on live bars | `smcbot/live/paper.py` |
| Live runner: new bars, M15 scans, risk, orders, restart from the journal | `smcbot/live/runner.py` |

```
python scripts/run_paper.py --test-from 2023-06-05 --test-days 5   # dry run on stored data
python scripts/run_paper.py                                        # live, MT5 open and logged in
```

MT5 only delivers prices here; no order is sent to it. A later MT5 demo
executor only has to offer the same `place`, `cancel_pending` and `update`.

The dashboard only binds to 127.0.0.1 or a Tailscale address (100.64.0.0/10)
and needs the password on every page.

## Curve-fitted experiment (21 Dec 2026)

`smcbot/research/nasdaq_fit.py`, `scripts/run_nasdaq_fit.py`: a Nasdaq rule set
picked from about 12,000 variants because it was profitable and FTMO-safe on
2019-2023. It is an experiment Nico asked for, not a tested edge: with the rules
frozen it lost money on 2011-2018. 2024-2026 stays untouched. It is not connected
to the paper bot.

`smcbot/research/nasdaq_ride.py` (`--strategy ride`): the follow-up. Buy unusually
strong Nasdaq up days and hold to the close. Positive on 2011-2018 and 2019-2023,
but both periods were used to pick it. Pass rule fixed beforehand (21 Dec 2026):
profit factor of at least 1.15 after costs and no FTMO 1-Step limit hit at 0.75%
risk, on 2024 to 2026 with unchanged rules.

**Final test, run once on 21 Dec 2026 (2 Jan 2024 to 13 Nov 2026): FAILED.** 135
trades, PF 1.11, +4.6% in total (2024 +11.4%, 2025 -4.3%, 2026 -2.4%), 48 of 145
FTMO starts hit the max loss. Nasdaq 2024-2026 is now used up. The assumed spread
grew with the index to about 4 points; with 2 points PF would be 1.27, but that
was calculated afterwards and does not change the verdict.

Nico decided on 21 Dec 2026 to let it run on paper anyway, to collect new data:

| Part | File |
| --- | --- |
| Second paper bot, own process and own journal mode `nasdaq` | `smcbot/live/nasdaq.py`, `scripts/run_nasdaq_paper.py` |

It needs MT5 open (symbol `USTEC` on MetaQuotes-Demo). That server quotes a flat
0.9 point spread and cannot trade indices, so the bot charges at least 1.8 points
and logs the live spread and the result with backtest costs next to it. Checked on
four stretches of 2022: 20 of 20 trades identical to the backtest. US half days
and holidays are skipped.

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

## Spec v4.1: TJR 2026 on S&P 500 and Nasdaq (21 Dec 2026)

v4 failed step 1 and found none of TJR's four video trades; v4.1 (same day) corrects the rules on the five video days only.
Rules and pass criteria: https://claude.ai/artifact/4qw4USsUoqiev2DKri1nsc (fixed before any index data was loaded).
Code: `smcbot/strategy/tjr.py`, `smcbot/backtest/tjr_test.py`, news days in `config/us_news_days.csv`.

```
python scripts/fetch_histdata.py --symbols SPXUSD NSXUSD --start-year 2019 --end-year 2023
python scripts/import_histdata.py --symbols SPXUSD NSXUSD
python scripts/run_tjr.py check-data
python scripts/run_tjr.py step1 --confirm-once     # 2019-2023, once
python scripts/run_tjr.py step2 --confirm-once     # 2024-26, once, locked until step 1 passes
```

## Run

```
pip install -r requirements.txt
python -m pytest
python scripts/check_data.py            # gate 1
python scripts/find_setups.py           # phase 2: setups 2019-2023, review sample
python scripts/build_review_page.py     # reports/setup_review.html
```

Exploratory exit variants of v4.1 (early partial profit, Nasdaq only) on 2019-2023, no proof: `python scripts/run_tjr_explore.py`,
result in `reports/tjr_explore_exits.md`. All four failed.
Same setup on M15/M5 for the indexes, EURUSD/GBPUSD and gold: `python scripts/run_tjr_m15.py`, result in
`reports/tjr_m15.md`. All three groups failed (profit factor 0.61 to 0.64); no edge even without costs.
