"""One SQLite file for everything the live system does.

Every bot writes here and the dashboard only reads. Each row carries the mode
("replay" or "demo") and the strategy name, so replays and the demo account
never mix and several strategies can run side by side later.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,            -- UTC ISO time of the event (market time in a replay)
    mode TEXT NOT NULL,
    bot TEXT NOT NULL,           -- feed | scanner | rater | risk | executor | tracker | health
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    data TEXT                    -- JSON
);
CREATE TABLE IF NOT EXISTS setups (
    id TEXT NOT NULL,            -- stable id, see scanner.setup_id
    mode TEXT NOT NULL,
    strategy TEXT NOT NULL,
    version TEXT NOT NULL,       -- code + config version at the time
    symbol TEXT NOT NULL,
    session TEXT NOT NULL,
    side INTEGER NOT NULL,
    order_time TEXT NOT NULL,
    expiry TEXT NOT NULL,
    entry REAL NOT NULL,
    sl REAL NOT NULL,
    tp1 REAL,
    tp2 REAL,
    rr1 REAL,
    skip_reason TEXT,            -- strategy filter (no target, news, ...)
    grade TEXT,                  -- rater, record only
    grade_points TEXT,           -- JSON
    decision TEXT,               -- approved | vetoed | skipped
    veto TEXT,                   -- risk manager reason
    risk_pct REAL,
    data TEXT,                   -- full setup as JSON
    PRIMARY KEY (id, mode, strategy)
);
CREATE TABLE IF NOT EXISTS trades (
    setup_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    strategy TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side INTEGER NOT NULL,
    status TEXT NOT NULL,        -- pending | filled | expired | cancelled_extreme | cancelled_news | closed
    fill_time TEXT,
    exit_time TEXT,
    exit_reason TEXT,
    r REAL,
    risk_pct REAL,
    pnl_pct REAL,                -- r x risk_pct, in % of the account
    PRIMARY KEY (setup_id, mode, strategy)
);
CREATE TABLE IF NOT EXISTS heartbeats (
    bot TEXT NOT NULL,
    mode TEXT NOT NULL,
    at TEXT NOT NULL,            -- wall clock UTC
    market_time TEXT,
    status TEXT NOT NULL,
    PRIMARY KEY (bot, mode)
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_at ON events(mode, at);
CREATE INDEX IF NOT EXISTS ix_setups_time ON setups(mode, order_time);
"""


def _iso(ts) -> str | None:
    if ts is None:
        return None
    if hasattr(ts, "isoformat"):
        return ts.isoformat()
    return str(ts)


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL" if self.path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self.con.executescript(SCHEMA)
        self.con.commit()

    # -- writing ----------------------------------------------------------
    def event(self, at, mode: str, bot: str, kind: str, message: str, data: dict | None = None, commit=True):
        self.con.execute("INSERT INTO events(at, mode, bot, kind, message, data) VALUES (?,?,?,?,?,?)",
                         (_iso(at), mode, bot, kind, message, json.dumps(data, default=str) if data else None))
        if commit:
            self.con.commit()

    def has_setup(self, setup_id: str, mode: str, strategy: str) -> bool:
        return self.con.execute("SELECT 1 FROM setups WHERE id=? AND mode=? AND strategy=?",
                                (setup_id, mode, strategy)).fetchone() is not None

    def save_setup(self, row: dict, commit=True):
        cols = list(row)
        self.con.execute(f"INSERT OR REPLACE INTO setups({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                         [_iso(row[c]) if c in ("order_time", "expiry") else row[c] for c in cols])
        if commit:
            self.con.commit()

    def save_trade(self, row: dict, commit=True):
        cols = list(row)
        self.con.execute(f"INSERT OR REPLACE INTO trades({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                         [_iso(v) for v in row.values()])
        if commit:
            self.con.commit()

    def heartbeat(self, bot: str, mode: str, status: str = "ok", market_time=None, commit=True):
        self.con.execute("INSERT OR REPLACE INTO heartbeats(bot, mode, at, market_time, status) VALUES (?,?,?,?,?)",
                         (bot, mode, now_utc(), _iso(market_time), status))
        if commit:
            self.con.commit()

    def set(self, key: str, value: str):
        self.con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (key, value))
        self.con.commit()

    def get(self, key: str, default: str | None = None) -> str | None:
        r = self.con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def kill_switch_on(self) -> bool:
        return self.get("kill_switch", "off") == "on"

    def commit(self):
        self.con.commit()

    def clear_mode(self, mode: str):
        for t in ("events", "setups", "trades", "heartbeats"):
            self.con.execute(f"DELETE FROM {t} WHERE mode=?", (mode,))
        self.con.commit()

    # -- reading ----------------------------------------------------------
    def rows(self, sql: str, args=()) -> list[sqlite3.Row]:
        return self.con.execute(sql, args).fetchall()
