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

## Status: phase 1 (foundations)

| Part | File |
| --- | --- |
| Broker clock and time zones | `smcbot/timeutil.py` |
| Sessions and liquidity windows | `smcbot/sessions.py` |
| Instruments | `smcbot/data/instruments.py` |
| History download (Dukascopy, M1 bid/ask) | `smcbot/data/dukascopy.py`, `scripts/download_history.py` |
| Resampling (M5, M15, H1, broker-aligned H4 and D1) | `smcbot/data/candles.py` |
| Data checks for gate 1 | `smcbot/data/quality.py`, `scripts/check_data.py` |

## Run

```
pip install -r requirements.txt
python -m pytest
python scripts/download_history.py --start 2019-01-01 --end 2026-11-30
python scripts/check_data.py
```
