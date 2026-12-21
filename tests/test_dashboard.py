"""Dashboard: login on every page, demo banner, German pages, kill switch."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from candles_helper import london_short_scenario, m1_from
from smcbot.dashboard import auth
from smcbot.dashboard.app import BANNER, create_app
from smcbot.live.db import DB
from smcbot.live.replay import run_replay

PW = "richtig-langes-passwort"


@pytest.fixture
def client(tmp_path):
    path = tmp_path / "live.db"
    run_replay(DB(path), {"EURUSD": m1_from(london_short_scenario())}, "2024-03-04", "2024-03-06")
    app = create_app(str(path), auth.hash_password(PW, iterations=1000), "test-secret")
    return TestClient(app)


def login(c):
    return c.post("/login", data={"password": PW}, follow_redirects=False)


def test_every_page_needs_login(client):
    for url in ("/", "/setups", "/trades", "/system"):
        r = client.get(url, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.post("/kill", data={"state": "on"}, follow_redirects=False).status_code == 303
    assert client.get("/docs", follow_redirects=False).status_code in (303, 404)


def test_wrong_password_is_refused(client):
    r = client.post("/login", data={"password": "falsch"}, follow_redirects=False)
    assert r.headers["location"] == "/login?error=1"
    assert client.get("/", follow_redirects=False).status_code == 303


def test_pages_show_banner_and_replay_data(client):
    r = login(client)
    assert "httponly" in r.headers["set-cookie"].lower()
    for url, word in (("/", "Cockpit"), ("/kalender", "Kalender"), ("/setups", "EURUSD"), ("/trades", "EURUSD"), ("/system", "Replay fertig")):
        page = client.get(url + "?mode=replay")
        assert page.status_code == 200
        assert "Lernprojekt" in page.text and "nicht profitabel" in page.text
        assert word in page.text


def test_kill_switch_toggles(client):
    login(client)
    client.post("/kill", data={"state": "on", "mode": "replay"})
    assert "AKTIV" in client.get("/?mode=replay").text
    client.post("/kill", data={"state": "off", "mode": "replay"})
    assert "AKTIV" not in client.get("/?mode=replay").text


def test_password_hash_and_session():
    h = auth.hash_password("abc", iterations=1000)
    assert auth.check_password("abc", h) and not auth.check_password("abd", h)
    tok = auth.make_session("s", now=1000)
    assert auth.session_ok(tok, "s", now=1001)
    assert not auth.session_ok(tok, "other", now=1001)
    assert not auth.session_ok(tok, "s", now=1000 + 13 * 3600)


def test_cockpit_data_is_embedded_safely_and_static_needs_login(client):
    assert client.get("/static/cockpit.js", follow_redirects=False).status_code == 303
    assert client.get("/static/dash.css", follow_redirects=False).status_code == 200   # login page style
    login(client)
    page = client.get("/?mode=replay").text
    assert 'id="data"' in page and "</script><script" in page
    blob = page.split('id="data">')[1].split("</script>")[0]
    assert "<" not in blob
    assert client.get("/static/cockpit.js").status_code == 200


def test_nasdaq_bot_has_its_own_account_and_banner(client):
    login(client)
    page = client.get("/?mode=nasdaq").text
    assert "Schlusstest 2024 bis 2026 nicht bestanden" in page and "PF 1.01" not in page
    assert '"mode": "nasdaq"' in page and "EURUSD" not in page
    for url in ("/kalender", "/setups", "/trades", "/system"):
        assert client.get(url + "?mode=nasdaq").status_code == 200
    assert "PF 1.01" in client.get("/?mode=paper").text
