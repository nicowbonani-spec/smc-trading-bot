"""Dashboard: a small read-mostly web app on top of the live database.

German UI. Login required on every page. The only thing it can change is the
kill switch. A fixed banner says on every page that this is a demo learning
project with a strategy that was not profitable in the backtest.

Run with scripts/run_dashboard.py, which binds to 127.0.0.1 by default.
Reach it from the phone only through a private network (Tailscale), never
through an open port.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from ..live.db import DB
from . import auth
from .views import as_script, snapshot

BANNER = "DEMO \u00b7 Lernprojekt \u00b7 Diese Strategie war im Backtest nicht profitabel (PF 1.01). Kein echtes Geld."

NASDAQ_BANNER = ("PAPER \u00b7 Test \u00b7 Schlusstest 2024 bis 2026 nicht bestanden (PF 1.11, n\u00f6tig 1.15). "
                 "Kein echtes Geld.")

REASONS = {
    "no_target_1_5r": "kein Ziel mit 1.5R", "price_already_past_entry": "Preis schon über Entry",
    "bad_stop": "Stop ungültig", "news": "News-Sperre", "bias": "gegen Trendfilter",
    "no_order_block": "kein Order Block", "position_open": "Position im selben Markt offen",
    "same_risk_group_open": "EURUSD/GBPUSD zählt als eine Position", "max_open_risk": "offenes Risiko über 2%",
    "daily_loss_count": "2 Verluste heute", "daily_loss_pct": "Tagesverlust -1.5% erreicht",
    "kill_switch": "Not-Aus aktiv", "spread_too_wide": "Spread zu hoch", "data_late": "zu spät erkannt (Datenlücke)",
    "down_day": "Ausbruch nach unten, kein Trade",
}
DECISIONS = {"approved": "freigegeben", "vetoed": "abgelehnt", "skipped": "Regel-Filter"}
STATUS = {"closed": "geschlossen", "expired": "nicht gefüllt (abgelaufen)", "cancelled_extreme": "storniert (Extrem)",
          "cancelled_news": "storniert (News)", "excluded": "ausgeschlossen (Datenlücke)", "kill_switch": "storniert (Not-Aus)", "data_late": "zu spät", "filled": "offen", "pending": "wartet", "no_data": "keine Daten",
          "cancelled_kill": "storniert (Not-Aus)"}
EXITS = {"stop": "Stop", "breakeven": "Breakeven", "tp1_then_stop": "TP1, Rest Stop", "tp2": "TP2",
         "target": "Ziel", "time_exit": "Zeit-Exit 16:00 NY", "end_of_data": "Datenende"}
BOTS = [("feed", "Datenfeed"), ("scanner", "Scanner"), ("rater", "Rater"), ("risk", "Risk Manager"),
        ("executor", "Executor"), ("tracker", "Tracker")]
MODES = {"paper": "SMC-Bot (Paper)", "nasdaq": "Nasdaq-Bot (Paper)", "replay": "Replay (alte Daten)", "demo": "Demo-Konto (MT5)"}

STATIC = Path(__file__).parent / "static"



def _fmt_t(s: str | None) -> str:
    if not s:
        return ""
    try:
        t = datetime.fromisoformat(s)
        return t.astimezone(timezone.utc).strftime("%d.%m.%y %H:%M")
    except ValueError:
        return escape(s)


def _pct(x: float | None, d=2) -> str:
    if x is None:
        return ""
    cls = "pos" if x > 0 else "neg" if x < 0 else ""
    return f'<span class="{cls}">{x:+.{d}f}%</span>'


def _num(x: float | None, f: str) -> str:
    return '' if x is None else format(x, f)


def _r(x: float | None) -> str:
    if x is None:
        return ""
    cls = "pos" if x > 0 else "neg" if x < 0 else ""
    return f'<span class="{cls}">{x:+.2f}R</span>'


def create_app(db_path: str, password_hash: str, secret: str, secure_cookie: bool = False) -> FastAPI:
    if not password_hash or not secret:
        raise ValueError("DASHBOARD_PASSWORD_HASH and DASHBOARD_SECRET must be set (see README)")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    db = DB(db_path)
    cookie = "smcbot_session"

    def page(request: Request, title: str, body: str, active: str, scripts: tuple = (), data: dict | None = None) -> HTMLResponse:
        mode = _mode(request)
        tabs = [("/", "Cockpit", ""), ("/kalender", "Kalender", ""), ("/setups", "Setups", "minor"),
                ("/trades", "Trades", "minor"), ("/system", "System", "minor")]
        nav = "".join(f'<a href="{u}?mode={mode}" class="{c} {"on" if u == active else ""}">{n}</a>' for u, n, c in tabs)
        opts = "".join(f'<option value="{k}" {"selected" if k == mode else ""}>{v}</option>' for k, v in MODES.items())
        sel = (f'<form method="get" action="{active}"><label class="dim" for="mode" style="font-size:13px;margin-right:6px">Konto</label>'
               f'<select id="mode" name="mode" onchange="this.form.submit()">{opts}</select></form>')
        js = "".join(f'<script src="/static/{n}"></script>' for n in (("common.js",) + scripts if scripts else ()))
        dat = f'<script type="application/json" id="data">{as_script(data)}</script>' if data is not None else ""
        name = "Nasdaq-Bot" if mode == "nasdaq" else "SMC-Bot"
        banner = NASDAQ_BANNER if mode == "nasdaq" else BANNER
        html = (f'<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" '
                f'content="width=device-width,initial-scale=1"><title>{escape(title)} · {name}</title>'
                f'<link rel="stylesheet" href="/static/dash.css"></head><body><div class="banner">{escape(banner)}</div>'
                f'<nav><span class="brand"><i></i>{name}</span>{nav}<span class="sp"></span>{sel}<a href="/logout" class="minor">Abmelden</a></nav>'
                f'<main>{body}</main>{dat}{js}</body></html>')
        return HTMLResponse(html, headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    @app.middleware("http")
    async def require_login(request: Request, call_next):
        if request.url.path in ("/login", "/static/dash.css") or auth.session_ok(request.cookies.get(cookie), secret):
            return await call_next(request)
        return RedirectResponse("/login", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    def login_form(error: str = ""):
        msg = '<p class="neg">Falsches Passwort.</p>' if error else ""
        return HTMLResponse(f'<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" '
                            f'content="width=device-width,initial-scale=1"><title>Anmelden</title><link rel="stylesheet" href="/static/dash.css">'
                            f'</head><body><div class="banner">{escape(BANNER)}</div><div class="login panel">'
                            f'<h1>SMC-Bot anmelden</h1>{msg}<form method="post" action="/login">'
                            f'<label class="k">Passwort</label><input type="password" name="password" autofocus>'
                            f'<button type="submit">Anmelden</button></form></div></body></html>')

    @app.post("/login")
    async def login(password: str = Form("")):
        if not auth.check_password(password, password_hash):
            await asyncio.sleep(1.0)       # slows down guessing
            return RedirectResponse("/login?error=1", status_code=303)
        r = RedirectResponse("/", status_code=303)
        r.set_cookie(cookie, auth.make_session(secret), httponly=True, samesite="strict", secure=secure_cookie,
                     max_age=auth.SESSION_HOURS * 3600)
        return r

    @app.get("/logout")
    def logout():
        r = RedirectResponse("/login", status_code=303)
        r.delete_cookie(cookie)
        return r

    def _mode(request: Request) -> str:
        m = request.query_params.get("mode") or db.get("dashboard_mode", "paper")
        return m if m in MODES else "paper"

    @app.get("/", response_class=HTMLResponse)
    def cockpit(request: Request):
        mode = _mode(request)
        kill = db.kill_switch_on()
        ks = (f'<form method="post" action="/kill" class="kill"><input type="hidden" name="mode" value="{mode}">'
              f'<input type="hidden" name="state" value="{"off" if kill else "on"}">'
              f'<p style="margin:0 0 10px">Not-Aus: <b class="{"down" if kill else "up"}">'
              f'{"AKTIV, keine neuen Orders" if kill else "aus, Bots dürfen handeln"}</b></p>'
              f'<button type="submit" class="{"calm" if kill else "danger"}">'
              f'{"Not-Aus aufheben" if kill else "Not-Aus: alles stoppen"}</button></form>')
        grade_note = ("Risiko 0,75 % pro Trade, höchstens ein Trade pro Tag. "
                      if mode == "nasdaq" else "Die Note A/B/C wird nur aufgezeichnet und filtert nichts. ")
        body = (f'<h1 id="title">{escape(MODES[mode])}</h1><p class="sub" id="subtitle"></p>'
                '<div class="grid" id="kpis" style="margin-bottom:14px"></div>'
                '<div class="grid">'
                '<section class="panel c8"><h2>Kontostand in % <span class="sp"></span><span class="seg" id="ranges"></span></h2>'
                '<div class="chart" id="eq"><svg height="260" aria-label="Kontostand in Prozent"></svg><div class="tip" id="eqtip"></div></div></section>'
                '<section class="panel c4"><h2>Trades nach Markt</h2><div id="donut"></div></section>'
                '<section class="panel c8"><h2>Neueste Setups <span class="sp"></span><a class="dim" style="font-size:13px" '
                f'href="/setups?mode={mode}">alle</a></h2><div id="signals"></div></section>'
                f'<section class="panel c4"><h2>Bots</h2><div class="bots" id="bots"></div>{ks}</section>'
                '<section class="panel c6"><h2>Ergebnis pro Woche</h2><div id="weeks"></div></section>'
                '<section class="panel c6"><h2>Letzte Trades <span class="sp"></span><a class="dim" style="font-size:13px" '
                f'href="/trades?mode={mode}">alle</a></h2><div id="recent"></div></section>'
                '</div><p class="foot">Alle Zahlen nach Spread, Kommission und Slippage. Kontostand in Prozent, Start = 100 %. '
                f'{grade_note}Zeiten in Schweizer Zeit.</p>')
        return page(request, "Cockpit", body, "/", ("cockpit.js",), snapshot(db, mode))

    @app.get("/kalender", response_class=HTMLResponse)
    def kalender(request: Request):
        mode = _mode(request)
        body = ('<div class="cal-head" id="head"></div>'
                '<div class="cal-nav" id="nav"><button type="button" data-v="-1">‹ Vormonat</button>'
                '<button type="button" data-v="now">Heute</button><button type="button" data-v="1">Nächster Monat ›</button></div>'
                '<div class="grid" id="mk" style="margin-bottom:18px"></div><div class="cal" id="cal"></div>'
                '<p class="foot">Tagesergebnis nach dem Schliessdatum der Trades, in Schweizer Zeit, in Prozent des Kontos. '
                'Grün = Tag im Plus, rot = im Minus. Vergangene Ergebnisse sagen nichts über die Zukunft.</p>')
        return page(request, "Kalender", body, "/kalender", ("kalender.js",), snapshot(db, mode))

    @app.post("/kill")
    def kill(state: str = Form(...), mode: str = Form("paper")):
        db.set("kill_switch", "on" if state == "on" else "off")
        db.event(datetime.now(timezone.utc), mode, "dashboard", "kill_switch",
                 "Not-Aus eingeschaltet" if state == "on" else "Not-Aus aufgehoben")
        return RedirectResponse(f"/?mode={mode}", status_code=303)

    @app.get("/setups", response_class=HTMLResponse)
    def setups(request: Request):
        mode = _mode(request)
        rows = db.rows("SELECT * FROM setups WHERE mode=? ORDER BY order_time DESC LIMIT 300", (mode,))
        body_rows = ""
        for r in rows:
            reason = r["veto"] or r["skip_reason"]
            body_rows += (f"<tr><td>{_fmt_t(r['order_time'])}</td><td>{escape(r['symbol'])}</td>"
                          f"<td>{'London' if r['session'] == 'london' else 'New York'}</td>"
                          f"<td>{'Long' if r['side'] == 1 else 'Short'}</td>"
                          f"<td class='num'>{r['entry']:.5g}</td><td class='num'>{r['sl']:.5g}</td>"
                          f"<td class='num'>{_num(r['tp1'], '.5g')}</td><td class='num'>{_num(r['rr1'], '.1f')}</td>"
                          f"<td>{escape(r['grade'] or '')}</td><td>{DECISIONS.get(r['decision'], r['decision'] or '')}</td>"
                          f"<td class='muted'>{escape(REASONS.get(reason, reason or ''))}</td></tr>")
        body = ('<h1>Setups</h1><p class="muted">Jedes gefundene Setup mit Entscheidung. Die Note (A/B/C) wird nur '
                'aufgezeichnet und filtert nichts. Zeiten in UTC.</p><div class="wrap"><table><tr><th>Order-Zeit</th>'
                '<th>Markt</th><th>Session</th><th>Richtung</th><th class="num">Entry</th><th class="num">Stop</th>'
                '<th class="num">Ziel 1</th><th class="num">R:R</th><th>Note</th><th>Entscheidung</th><th>Grund</th></tr>'
                + (body_rows or '<tr><td colspan="11" class="muted">Noch keine Setups</td></tr>') + '</table></div>')
        return page(request, "Setups", body, "/setups")

    @app.get("/trades", response_class=HTMLResponse)
    def trades(request: Request):
        mode = _mode(request)
        rows = db.rows("SELECT * FROM trades WHERE mode=? ORDER BY coalesce(exit_time, fill_time) DESC LIMIT 300",
                       (mode,))
        out = "".join(f"<tr><td>{_fmt_t(r['fill_time'])}</td><td>{_fmt_t(r['exit_time'])}</td>"
                      f"<td>{escape(r['symbol'])}</td><td>{'Long' if r['side'] == 1 else 'Short'}</td>"
                      f"<td>{STATUS.get(r['status'], r['status'])}</td><td>{EXITS.get(r['exit_reason'], r['exit_reason'] or '')}</td>"
                      f"<td class='num'>{_r(r['r'])}</td><td class='num'>{_pct(r['pnl_pct'])}</td></tr>" for r in rows)
        body = ('<h1>Trades</h1><p class="muted">Inklusive Spread, Kommission und Slippage. Zeiten in UTC.</p>'
                '<div class="wrap"><table><tr><th>Gefüllt</th><th>Geschlossen</th><th>Markt</th><th>Richtung</th>'
                '<th>Status</th><th>Ausstieg</th><th class="num">Ergebnis</th><th class="num">Konto</th></tr>'
                + (out or '<tr><td colspan="8" class="muted">Noch keine Trades</td></tr>') + '</table></div>')
        return page(request, "Trades", body, "/trades")

    @app.get("/system", response_class=HTMLResponse)
    def system(request: Request):
        mode = _mode(request)
        rows = db.rows("SELECT * FROM events WHERE mode=? ORDER BY id DESC LIMIT 300", (mode,))
        out = "".join(f"<tr><td>{_fmt_t(r['at'])}</td><td>{escape(r['bot'])}</td><td>{escape(r['message'])}</td></tr>"
                      for r in rows)
        version = db.get(f"{mode}_strategy") or "–"
        body = (f'<h1>System-Log</h1><p class="muted">Strategie-Version: {escape(version)}. Neueste zuerst.</p>'
                '<div class="wrap"><table><tr><th>Zeit (UTC)</th><th>Bot</th><th>Meldung</th></tr>'
                + (out or '<tr><td colspan="3" class="muted">Noch keine Einträge</td></tr>') + '</table></div>')
        return page(request, "System", body, "/system")

    return app
