"""Isolated planner, HTTP, SQLite and offline browser regression tests."""
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import ThreadingHTTPServer
from http.client import HTTPConnection
from io import BytesIO
import json
import threading
import os
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "frontend"
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(WEB))
    import accounts
    import serve
    monkeypatch.setattr(accounts, "DATABASE", tmp_path / "isolated.sqlite3")
    monkeypatch.setattr(serve, "CACHE", {})
    monkeypatch.setattr(serve, "urlopen", lambda *a, **kw: BytesIO(b'{}'))
    return accounts, serve


def hour(offset, aqi=30, **values):
    return dict(dict(at=(NOW+timedelta(hours=offset)).isoformat(), aqi=aqi,
                     temp=20, rain=0, wind=5, humidity=50), **values)


def plan(app, rows, duration=1, sensitive=False, activity="walk"):
    return app[0].best_interval(dict(rows=rows, duration=duration, activity=activity),
                                sensitive, NOW.timestamp())


@pytest.mark.parametrize("sensitive,limit,maximum", [(True,50,150),(False,100,200)])
def test_aqi_boundaries(app, sensitive, limit, maximum):
    for value in (limit, limit+1, maximum, maximum+1):
        result = plan(app, [hour(1,value)], sensitive=sensitive)
        if value > maximum:
            assert result is None
        else:
            assert result["caution"] == (value > limit)


@pytest.mark.parametrize("bad", [hour(-1),hour(49),hour(1,rain=101),hour(1,wind=-1),
                                 hour(1,float("nan")),hour(1,at="2026-01-01T01:00")])
def test_invalid_rows(app, bad):
    assert plan(app,[bad]) is None


def test_consecutive_and_ranking(app):
    assert plan(app,[hour(1),hour(3)],2) is None
    rows = [hour(5),hour(6),hour(1),hour(2),hour(8,5,temp=30),hour(9,5,temp=30)]
    assert plan(app,rows,2,activity="run")["start"] == hour(1)["at"]
    assert plan(app,rows,2,activity="walk")["start"] == hour(8)["at"]


@pytest.fixture
def server(app):
    handler = partial(app[1].Handler, directory=str(WEB))
    with ThreadingHTTPServer(("127.0.0.1",0),handler) as http:
        thread = threading.Thread(target=http.serve_forever,daemon=True)
        thread.start()
        try:
            yield f"127.0.0.1:{http.server_port}"
        finally:
            http.shutdown()
            thread.join()


def request(server,path,body=None,cookie=""):
    conn = HTTPConnection(server,timeout=5)
    try:
        conn.request("GET" if body is None else "POST", "/api/"+path,
                     json.dumps(body) if body is not None else None,
                     {"Origin":"http://"+server,"Cookie":cookie,"Content-Type":"application/json"})
        res = conn.getresponse()
        return res.status,res.read(),res.getheader("Set-Cookie")
    finally:
        conn.close()


def test_session_and_db(app,server):
    data = dict(email="qa@example.org",password="example-pass",healthProfile={"asthma":True})
    code,body,cookie = request(server,"auth/register",data)
    assert code == 200 and json.loads(body)["user"]["sensitiveGroup"]
    assert "HttpOnly" in cookie
    assert request(server,"auth/register",data)[0] == 409
    cookie = cookie.split(";")[0]
    with app[0].database() as db:
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM account").fetchone()[0] == 1
        db.execute("UPDATE session SET expires=0")
    assert json.loads(request(server,"auth/session",cookie=cookie)[1])["user"] is None
    assert request(server,"planner",{},cookie)[0] == 401


def test_proxy_cache_and_recovery(app,server,monkeypatch):
    payloads = iter([b'bad',b'[]',b'{"ok":true}'])
    monkeypatch.setattr(app[1],"urlopen",lambda *a,**k: BytesIO(next(payloads)))
    path = "airquality/hy/stations.json"
    assert [request(server,path)[0] for _ in range(4)] == [502,502,200,200]
    assert request(server,"airquality/fr/stations.json")[0] == 404


def test_browser(server):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("QA_CHROME"))
        page = browser.new_page(viewport={"width":1366,"height":850})
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror",lambda exc: errors.append(str(exc)))
        base = "http://"+server+"/"
        page.route("**/*",lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
        page.goto(base+"#planner")
        page.locator('a[href="#register?planner"]').first.click()
        page.fill('#account [name=email]',"demo@example.org")
        page.fill('#account [name=password]',"sample-password")
        page.locator('#account [name=asthma][value=yes]').check(force=True)
        page.click('#account [type=submit]')
        page.locator("#logout").wait_for()
        page.wait_for_url("**/#planner")
        page.locator("#plan-form").wait_for()
        page.locator("[data-theme-toggle]").first.click()
        page.reload()
        page.wait_for_selector('html[data-theme="dark"]')
        with page.expect_response(base+"api/auth/logout") as response:
            page.locator("#logout").click()
        assert response.value.status == 200
        assert page.request.get(base+"api/auth/session").json()["user"] is None
        page.reload()
        page.locator('a[href="#login?planner"]').first.wait_for()
        assert not errors
        browser.close()



def test_analysis_archive_report(server):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("QA_CHROME"))
        page = browser.new_page(viewport={"width":1440,"height":900})
        page.set_default_timeout(10000)
        base = "http://"+server+"/"
        page.route("**/*",lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
        page.goto(base+"#analysis",wait_until="networkidle")
        page.click("#language")
        page.fill("#place-search","Yerevan")
        page.press("#place-search","Enter")
        page.locator(".history-chart").first.wait_for()
        page.click('[data-metric="pm"]')
        page.locator(".chart-heading").first.wait_for()
        assert "PM2.5" in page.locator(".chart-heading").first.inner_text()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.click("#export-report")
        with page.expect_download() as download:
            page.click('[data-file="csv"]')
        assert len(download.value.path().read_bytes().splitlines()) >= 2
        page.click('[data-file="close"]')
        page.locator('[data-file="close"]').wait_for(state="hidden")
        browser.close()


