"""Scanner: runs the strategy core after every closed M15 candle.

It calls exactly the same Detector as the backtest, on the candles that are
closed at that moment (last `window_days` days), and returns only the setups
whose order goes in at this candle close. So live finds a setup at the same
moment and with the same prices as the backtest, or the replay gate fails.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict

import pandas as pd

from ..sessions import entry_session
from ..strategy.config import BASELINE, StrategyConfig
from ..strategy.detector import SESSIONS, Detector, Setup
from ..timeutil import NEW_YORK

M15 = pd.Timedelta(minutes=15)


def setup_id(s: Setup) -> str:
    """Stable id: the same setup gets the same id in replay, demo and backtest."""
    return f"{s.symbol}-{s.session}-{s.day.isoformat()}-{s.breach_time:%Y%m%dT%H%M}-{'L' if s.side == 1 else 'S'}"


def config_version(cfg: StrategyConfig) -> str:
    """Short hash of every strategy setting, stored with each setup and trade."""
    blob = json.dumps(asdict(cfg), sort_keys=True, default=str)
    return f"{cfg.name}-{hashlib.sha1(blob.encode()).hexdigest()[:8]}"


def is_scan_time(close_time: pd.Timestamp, cfg: StrategyConfig = BASELINE) -> bool:
    """True if the candle that just closed lies in an entry window."""
    sess = entry_session((close_time - pd.Timedelta(minutes=1)).to_pydatetime())
    return sess is not None and sess in cfg.sessions


class Scanner:
    def __init__(self, config: StrategyConfig = BASELINE, news: list[pd.Timestamp] | None = None,
                 window_days: int = 21):
        self.cfg, self.news, self.window = config, news, pd.Timedelta(days=window_days)

    def on_close(self, symbol: str, m15: pd.DataFrame, close_time: pd.Timestamp) -> list[Setup]:
        """m15: closed candles of `symbol` (open-time labels, UTC). Candles that
        open at or after close_time are ignored, so passing more data is safe."""
        close_time = pd.Timestamp(close_time)
        if not is_scan_time(close_time, self.cfg):
            return []
        win = m15[(m15.index >= close_time - self.window) & (m15.index < close_time)]
        if len(win) < 100:
            return []
        det = Detector(symbol, win, self.cfg, self.news)
        day = (close_time - pd.Timedelta(minutes=1)).tz_convert(NEW_YORK).date()
        out = []
        for session in self.cfg.sessions:
            w0, w1 = (pd.Timestamp(x) for x in SESSIONS[session][0].bounds_utc(day))
            if not (w0 < close_time <= w1 + M15):
                continue
            out += [s for s in det.run_session(day, session) if s.order_time == close_time]
        return out
