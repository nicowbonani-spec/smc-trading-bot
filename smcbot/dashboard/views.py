"""Data for the Cockpit and Kalender pages, read from the journal.

Everything here is real journal data. Nothing is estimated or filled in: an
empty account gives empty lists, and the pages show an empty state.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from ..live.db import DB

LOCAL = ZoneInfo("Europe/Zurich")      # Nico's time zone for days and the calendar


def _local(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.fromisoformat(s).astimezone(LOCAL)


def _spread_note(db: DB, mode: str) -> str | None:
    """Last daily spread summary of the Nasdaq bot."""
    rows = db.rows("SELECT message FROM events WHERE mode=? AND kind='spread' ORDER BY id DESC LIMIT 1", (mode,))
    return rows[0]["message"] if rows else None


def snapshot(db: DB, mode: str) -> dict:
    closed = []
    for t in db.rows("SELECT * FROM trades WHERE mode=? AND r IS NOT NULL ORDER BY exit_time", (mode,)):
        ex, fi = _local(t["exit_time"]), _local(t["fill_time"])
        closed.append(dict(
            id=t["setup_id"], symbol=t["symbol"], side=t["side"], r=round(t["r"], 3),
            pnl=round(t["pnl_pct"] or 0.0, 4), reason=t["exit_reason"],
            exit=ex.isoformat(timespec="minutes"), day=ex.date().isoformat(),
            hold=round((ex - fi).total_seconds() / 60) if fi else None))
    open_ = [dict(id=t["setup_id"], symbol=t["symbol"], side=t["side"], status=t["status"])
             for t in db.rows("SELECT * FROM trades WHERE mode=? AND status IN ('pending','filled')", (mode,))]
    setups = [dict(t=_local(s["order_time"]).isoformat(timespec="minutes"), symbol=s["symbol"], side=s["side"],
                   session=s["session"], grade=s["grade"], decision=s["decision"],
                   reason=s["veto"] or s["skip_reason"], rr=s["rr1"])
              for s in db.rows("SELECT * FROM setups WHERE mode=? ORDER BY order_time DESC LIMIT 8", (mode,))]
    n_setups = db.rows("SELECT count(*) n FROM setups WHERE mode=?", (mode,))[0]["n"]
    now = datetime.now(timezone.utc)
    bots = []
    for h in db.rows("SELECT * FROM heartbeats WHERE mode=?", (mode,)):
        age = (now - datetime.fromisoformat(h["at"])).total_seconds()
        bots.append(dict(bot=h["bot"], status=h["status"], age=round(age),
                         market=_local(h["market_time"]).isoformat(timespec="minutes") if h["market_time"] else None))
    return dict(mode=mode, closed=closed, open=open_, setups=setups, n_setups=n_setups, bots=bots,
                kill=db.kill_switch_on(), spread=_spread_note(db, mode), period=db.get(f"{mode}_period"), version=db.get(f"{mode}_strategy"),
                today=datetime.now(LOCAL).date().isoformat())


def as_script(data: dict) -> str:
    """JSON for a <script type=application/json> block; '<' is escaped so no text can close the tag."""
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
