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

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..live.db import DB
from . import auth

BANNER = "DEMO \u00b7 Lernprojekt \u00b7 Diese Strategie war im Backtest nicht profitabel (PF 1.01). Kein echtes Geld."

REASONS = {
    "no_target_1_5r": "kein Ziel mit 1.5R", "price_already_past_entry": "Preis schon über Entry",
    "bad_stop": "Stop ungültig", "news": "News-Sperre", "bias": "gegen Trendfilter",
    "no_order_block": "kein Order Block", "position_open": "Position im selben Markt offen",
    "same_risk_group_open": "EURUSD/GBPUSD zählt als eine Position", "max_open_risk": "offenes Risiko über 2%",
    "daily_loss_count": "2 Verluste heute", "daily_loss_pct": "Tagesverlust -1.5% erreicht",
    "kill_switch": "Not-Aus aktiv", "spread_too_wide": "Spread zu hoch",
}
DECISIONS = {"approved": "freigegeben", "vetoed": "abgelehnt", "skipped": "Regel-Filter"}
STATUS = {"closed": "geschlossen", "expired": "nicht gefüllt (abgelaufen)", "cancelled_extreme": "storniert (Extrem)",
          "cancelled_news": "storniert (News)", "filled": "offen", "pending": "wartet", "no_data": "keine Daten"}
EXITS = {"stop": "Stop", "breakeven": "Breakeven", "tp1_then_stop": "TP1, Rest Stop", "tp2": "TP2",
         "target": "Ziel", "time_exit": "Zeit-Exit 16:00 NY", "end_of_data": "Datenende"}
BOTS = [("feed", "Datenfeed"), ("scanner", "Scanner"), ("rater", "Rater"), ("risk", "Risk Manager"),
        ("executor", "Executor"), ("tracker", "Tracker")]
MODES = {"paper": "Paper-Konto (Live-Kurse)", "replay": "Replay (alte Daten)", "demo": "Demo-Konto (MT5)"}

CSS = """
:root{--bg:#f6f6f4;--card:#fff;--ink:#191919;--ink2:#666;--line:#e3e3e0;--blue:#257de0;--good:#0a7d24;--bad:#c62828;--warn:#9a6a00}
@media (prefers-color-scheme:dark){:root{--bg:#121212;--card:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#2c2c2c;--blue:#338ced;--good:#3cc25a;--bad:#ef6b6b;--warn:#e0a63a}}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--ink)}
.banner{position:sticky;top:0;z-index:5;background:#b3261e;color:#fff;font-weight:600;padding:8px 14px;text-align:center;font-size:14px}
nav{display:flex;gap:4px;flex-wrap:wrap;padding:10px 14px;border-bottom:1px solid var(--line);background:var(--card)}
nav a{color:var(--ink2);text-decoration:none;padding:6px 10px;border-radius:8px}nav a.on{background:var(--bg);color:var(--ink);font-weight:600}
nav .sp{flex:1}main{max-width:1100px;margin:0 auto;padding:16px 14px 40px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
.k{color:var(--ink2);font-size:13px}.v{font-size:24px;font-weight:650;margin-top:2px}
h1{font-size:20px;margin:4px 0 14px}h2{font-size:16px;margin:22px 0 8px}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;font-size:14px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);white-space:nowrap}th{color:var(--ink2);font-weight:600;font-size:13px}
.wrap{overflow-x:auto}.num{text-align:right;font-variant-numeric:tabular-nums}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}
.ok{background:var(--good)}.old{background:var(--warn)}.no{background:var(--bad)}
.pos{color:var(--good)}.neg{color:var(--bad)}.muted{color:var(--ink2)}
button{font:inherit;padding:8px 14px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}
button.danger{background:var(--bad);color:#fff;border:none}
form.inline{display:inline}select{font:inherit;padding:5px;border-radius:8px}
.login{max-width:340px;margin:60px auto}.login input{width:100%;font:inherit;padding:9px;margin:8px 0 12px;border-radius:8px;border:1px solid var(--line)}
svg text{fill:var(--ink2);font-size:11px}
"""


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


def equity_svg(points: list[tuple[str, float]], w=1000, h=220) -> str:
    """Equity in % of the start balance, one 2px line, a tooltip per point."""
    if len(points) < 2:
        return '<p class="muted">Noch zu wenige geschlossene Trades für eine Kurve.</p>'
    vals = [v for _, v in points]
    lo, hi = min(vals + [100.0]), max(vals + [100.0])
    pad = (hi - lo) * 0.1 or 0.5
    lo, hi = lo - pad, hi + pad
    L, R, T, B = 48, 10, 10, 24
    x = lambda i: L + (w - L - R) * i / (len(points) - 1)
    y = lambda v: T + (h - T - B) * (hi - v) / (hi - lo)
    path = " ".join(f"{'M' if i == 0 else 'L'}{x(i):.1f},{y(v):.1f}" for i, (_, v) in enumerate(points))
    ticks = [lo + (hi - lo) * k / 4 for k in range(5)]
    grid = "".join(f'<line x1="{L}" x2="{w - R}" y1="{y(t):.1f}" y2="{y(t):.1f}" stroke="var(--line)"/>'
                   f'<text x="{L - 6}" y="{y(t) + 4:.1f}" text-anchor="end">{t:.1f}%</text>' for t in ticks)
    base = f'<line x1="{L}" x2="{w - R}" y1="{y(100):.1f}" y2="{y(100):.1f}" stroke="var(--ink2)" stroke-dasharray="3 3"/>'
    hits = "".join(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="7" fill="transparent">'
                   f'<title>{_fmt_t(t)}: {v:.2f}%</title></circle>' for i, (t, v) in enumerate(points))
    labels = (f'<text x="{L}" y="{h - 6}">{_fmt_t(points[0][0])[:8]}</text>'
              f'<text x="{w - R}" y="{h - 6}" text-anchor="end">{_fmt_t(points[-1][0])[:8]}</text>')
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="Kontostand in Prozent">'
            f'{grid}{base}<path d="{path}" fill="none" stroke="var(--blue)" stroke-width="2"/>{hits}{labels}</svg>')


def create_app(db_path: str, password_hash: str, secret: str, secure_cookie: bool = False) -> FastAPI:
    if not password_hash or not secret:
        raise ValueError("DASHBOARD_PASSWORD_HASH and DASHBOARD_SECRET must be set (see README)")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    db = DB(db_path)
    cookie = "smcbot_session"

    def page(request: Request, title: str, body: str, active: str) -> HTMLResponse:
        mode = request.query_params.get("mode") or db.get("dashboard_mode", "paper")
        tabs = [("/", "Übersicht"), ("/setups", "Setups"), ("/trades", "Trades"), ("/system", "System")]
        nav = "".join(f'<a href="{u}?mode={mode}" class="{"on" if u == active else ""}">{n}</a>' for u, n in tabs)
        opts = "".join(f'<option value="{k}" {"selected" if k == mode else ""}>{v}</option>' for k, v in MODES.items())
        sel = (f'<form class="inline" method="get" action="{active}"><select name="mode" onchange="this.form.submit()">'
               f'{opts}</select></form>')
        html = (f'<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" '
                f'content="width=device-width,initial-scale=1"><title>{escape(title)} · SMC-Bot</title>'
                f'<style>{CSS}</style></head><body><div class="banner">{escape(BANNER)}</div>'
                f'<nav>{nav}<span class="sp"></span>{sel}<a href="/logout">Abmelden</a></nav>'
                f'<main>{body}</main></body></html>')
        return HTMLResponse(html, headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    @app.middleware("http")
    async def require_login(request: Request, call_next):
        if request.url.path in ("/login",) or auth.session_ok(request.cookies.get(cookie), secret):
            return await call_next(request)
        return RedirectResponse("/login", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    def login_form(error: str = ""):
        msg = '<p class="neg">Falsches Passwort.</p>' if error else ""
        return HTMLResponse(f'<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" '
                            f'content="width=device-width,initial-scale=1"><title>Anmelden</title><style>{CSS}</style>'
                            f'</head><body><div class="banner">{escape(BANNER)}</div><div class="login card">'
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
    def overview(request: Request):
        mode = _mode(request)
        tr = db.rows("SELECT * FROM trades WHERE mode=? AND r IS NOT NULL ORDER BY exit_time", (mode,))
        eq = 100.0
        for t in tr:
            eq *= 1 + (t["pnl_pct"] or 0) / 100
        n_set = db.rows("SELECT decision, count(*) n FROM setups WHERE mode=? GROUP BY decision", (mode,))
        counts = {r["decision"]: r["n"] for r in n_set}
        wins = sum(1 for t in tr if t["r"] > 0)
        gross_w = sum(t["r"] for t in tr if t["r"] > 0)
        gross_l = -sum(t["r"] for t in tr if t["r"] < 0)
        pf = f"{gross_w / gross_l:.2f}" if gross_l else "–"
        last_day = tr[-1]["exit_time"][:10] if tr else None
        day_pnl = sum(t["pnl_pct"] or 0 for t in tr if last_day and t["exit_time"].startswith(last_day))
        kill = db.kill_switch_on()
        period = db.get(f"{mode}_period")
        cards = [("Kontostand", f"{eq - 100:+.2f}%", "seit Start"),
                 ("Trades", str(len(tr)), f"{wins} Gewinner" if tr else "noch keine"),
                 ("Profit-Faktor", pf, "unter 1 = Verlust"),
                 ("Letzter Handelstag", _pct(day_pnl) if last_day else "–", "Tageslimit -1.5%"),
                 ("Setups gefunden", str(sum(counts.values())),
                  f"{counts.get('approved', 0)} freigegeben, {counts.get('vetoed', 0)} abgelehnt")]
        grid = "".join(f'<div class="card"><div class="k">{k}</div><div class="v">{v}</div>'
                       f'<div class="k">{s}</div></div>' for k, v, s in cards)
        now = datetime.now(timezone.utc)
        hb = {r["bot"]: r for r in db.rows("SELECT * FROM heartbeats WHERE mode=?", (mode,))}
        lights = ""
        for bot, name in BOTS:
            r = hb.get(bot)
            if r is None:
                cls, txt = "no", "kein Lebenszeichen"
            else:
                age = now - datetime.fromisoformat(r["at"])
                cls = "ok" if age < timedelta(minutes=5) or mode == "replay" else "old"
                if r["status"] != "ok":
                    cls = "no"
                txt = ("KURSE VERALTET · " if r["status"] == "stale" else "") + f"zuletzt {_fmt_t(r['at'])} UTC"
                if r["market_time"]:
                    txt += f" · Marktzeit {_fmt_t(r['market_time'])}"
            lights += f'<tr><td><span class="dot {cls}"></span>{name}</td><td class="muted">{txt}</td></tr>'
        open_rows = db.rows("SELECT * FROM trades WHERE mode=? AND status IN ('pending','filled')", (mode,))
        opens = "".join(f"<tr><td>{escape(t['symbol'])}</td><td>{'Long' if t['side'] == 1 else 'Short'}</td>"
                        f"<td>{STATUS.get(t['status'], t['status'])}</td></tr>" for t in open_rows) \
            or '<tr><td class="muted" colspan="3">Keine offenen Positionen</td></tr>'
        ks = (f'<form method="post" action="/kill"><input type="hidden" name="mode" value="{mode}">'
              f'<input type="hidden" name="state" value="{"off" if kill else "on"}">'
              f'<button class="{"" if kill else "danger"}" type="submit">'
              f'{"Not-Aus aufheben" if kill else "Not-Aus: alles stoppen"}</button></form>')
        curve = []
        e = 100.0
        for t in tr:
            e *= 1 + (t["pnl_pct"] or 0) / 100
            curve.append((t["exit_time"], e))
        body = (f'<h1>Übersicht · {MODES[mode]}</h1>'
                + (f'<p class="muted">Zeitraum: {escape(period)}</p>' if period else "")
                + f'<div class="grid">{grid}</div><h2>Kontostand in % (Start = 100%)</h2>'
                f'<div class="card">{equity_svg(curve)}</div>'
                f'<h2>Bots</h2><table>{lights}</table>'
                f'<h2>Offene Positionen</h2><table><tr><th>Markt</th><th>Richtung</th><th>Status</th></tr>{opens}</table>'
                f'<h2>Not-Aus</h2><div class="card"><p>Status: <b class="{"neg" if kill else "pos"}">'
                f'{"AKTIV, keine neuen Orders" if kill else "aus, Bots dürfen handeln"}</b></p>{ks}</div>')
        return page(request, "Übersicht", body, "/")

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
