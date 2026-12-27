import importlib
import json
import threading
from datetime import datetime, timedelta, timezone
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path


def test_registered_planner_flow(tmp_path, monkeypatch):
    frontend = Path(__file__).resolve().parents[1] / "frontend"
    monkeypatch.syspath_prepend(str(frontend))
    accounts = importlib.import_module("accounts")
    monkeypatch.setattr(accounts, "DATABASE", tmp_path / "accounts.sqlite3")
    serve = importlib.import_module("serve")
    handler = partial(serve.Handler, directory=str(frontend))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host = f"127.0.0.1:{server.server_port}"

        def request(method, path, body=None, cookie=None, origin=None):
            conn = HTTPConnection(host, timeout=5)
            headers = {"Origin": origin or "http://" + host, "Content-Type": "application/json"}
            if cookie:
                headers["Cookie"] = cookie
            try:
                conn.request(method, path, json.dumps(body) if body is not None else None, headers)
                answer = conn.getresponse()
                return answer.status, json.loads(answer.read()), answer.getheader("Set-Cookie")
            finally:
                conn.close()

        try:
            first = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            rows = [{"at": (first + timedelta(hours=i)).isoformat(), "aqi": value,
                "temp": 20, "wind": 8, "rain": 5, "humidity": 55} for i, value in enumerate((25, 155, 30, 40))]
            form = {"activity": "walk", "duration": 2, "rows": rows}
            credentials = {"email": "demo@example.test", "password": "demo-password",
                "healthProfile": {"asthma": True, "copd": False}}
            assert request("POST", "/api/planner", form)[0] == 401
            assert request("POST", "/api/auth/register", credentials, origin="https://example.test")[0] == 403
            status, result, cookie = request("POST", "/api/auth/register", credentials)
            assert status == 200 and result["user"]["email"] == credentials["email"]
            assert result["user"]["healthProfile"] == {"asthma": True, "copd": False}
            assert result["user"]["sensitiveGroup"]
            assert "HttpOnly" in cookie
            assert request("POST", "/api/auth/register", credentials)[0] == 409
            assert request("GET", "/api/auth/session", cookie=cookie)[1]["user"] is not None
            saved = request("PATCH", "/api/profile", {"healthProfile": {"asthma": True}}, cookie)
            assert saved[1]["user"]["sensitiveGroup"]
            status, result, _ = request("POST", "/api/planner", form, cookie)
            assert status == 200 and result["interval"]["start"] == rows[2]["at"]
            assert result["interval"]["worstAqi"] == 40
            assert result["interval"]["end"] == (first + timedelta(hours=4)).isoformat()
            form["rows"] = [rows[0], rows[2]]
            assert request("POST", "/api/planner", form, cookie)[1]["interval"] is None
            cleared = request("PATCH", "/api/profile", {"healthProfile": {}}, cookie)[1]
            assert cleared["user"]["healthProfile"] == {}
            assert not cleared["user"]["sensitiveGroup"]
            assert request("PATCH", "/api/profile", {"healthProfile": {"asthma": True}}, cookie)[0] == 200
            assert request("POST", "/api/auth/logout", {}, cookie)[0] == 200
            assert request("POST", "/api/planner", form, cookie)[0] == 401
            assert request("POST", "/api/auth/login", {**credentials, "password": "wrong-password"})[0] == 401
            assert request("POST", "/api/auth/login", credentials)[1]["user"]["healthProfile"]["asthma"]
        finally:
            server.shutdown()
            thread.join()



def test_account_directory_upgrade(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "frontend"))
    accounts = importlib.import_module("accounts")
    monkeypatch.delenv("SHUNCH_ACCOUNTS_DB", raising=False)
    monkeypatch.delenv("AIRMENIA_ACCOUNTS_DB", raising=False)
    old = tmp_path / ".airmenia" / "accounts.sqlite3"
    old.parent.mkdir()
    old.write_bytes(b"preserve")
    current = accounts.account_path(tmp_path)
    assert current == tmp_path / ".shunch" / old.name
    assert current.read_bytes() == b"preserve"
    assert accounts.account_path(tmp_path) == current
    monkeypatch.setenv("AIRMENIA_ACCOUNTS_DB", str(old))
    assert accounts.account_path(tmp_path) == old
    monkeypatch.setenv("SHUNCH_ACCOUNTS_DB", str(current))
    assert accounts.account_path(tmp_path) == current
