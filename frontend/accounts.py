"""Local Shunch accounts and authenticated activity planning."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie, CookieError
from pathlib import Path

def account_path(root):
    configured = os.getenv("SHUNCH_ACCOUNTS_DB") or os.getenv("AIRMENIA_ACCOUNTS_DB")
    if configured:
        return Path(configured)
    current = root / ".shunch"
    legacy = root / ".airmenia"
    if (legacy / "accounts.sqlite3").exists():
        if current.exists():
            raise RuntimeError("Both account directories exist. Set SHUNCH_ACCOUNTS_DB explicitly.")
        legacy.rename(current)
    return current / "accounts.sqlite3"


DATABASE = account_path(Path(__file__).resolve().parents[1])
FIELDS = ("asthma", "copd", "cardiovascular", "allergies", "pregnancy", "children", "elderly")
COOKIE = "shunch_session"
LIFETIME = 86400 * 7


@contextmanager
def database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("""CREATE TABLE IF NOT EXISTS account (
            id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, salt BLOB NOT NULL,
            password BLOB NOT NULL, health TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS session (
            token TEXT PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES account(id),
            expires INTEGER NOT NULL)""")
        yield db


def hash_password(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)


def profile(value):
    supplied = value if isinstance(value, dict) else {}
    result = {key: supplied[key] for key in FIELDS if type(supplied.get(key)) is bool}
    age = supplied.get("ageGroup")
    if age in ("under18", "18-64", "65+"):
        result.update(ageGroup=age, children=age=="under18", elderly=age=="65+")
    return result


def user(row):
    health = profile(json.loads(row["health"]))
    return {"email": row["email"], "healthProfile": health, "sensitiveGroup": any(health.get(k) is True for k in FIELDS)}


def session_token(handler):
    try:
        cookies = SimpleCookie(handler.headers.get("Cookie", ""))
    except CookieError:
        return ""
    token = cookies[COOKIE].value if COOKIE in cookies else ""
    return hashlib.sha256(token.encode()).hexdigest() if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) else ""


def cookie(value, max_age):
    return f"{COOKIE}={value}; Path=/; HttpOnly; SameSite=Strict" + (f"; Max-Age={max_age}" if max_age is not None else "")


def json_response(handler, payload, status=200, set_cookie=None):
    handler.respond(json.dumps(payload).encode(), status, set_cookie)


def handle(handler, method):
    path = handler.path
    routes = {
        ("POST", "/api/auth/password"), ("POST", "/api/auth/delete"),
        ("GET", "/api/auth/session"), ("POST", "/api/auth/login"), ("POST", "/api/auth/register"),
        ("POST", "/api/auth/logout"), ("PATCH", "/api/profile"), ("POST", "/api/planner"),
    }
    if (method, path) not in routes:
        return handler.send_error(404)
    if method != "GET":
        origin = handler.headers.get("Origin")
        host = handler.headers.get("Host", "")
        if handler.headers.get("Sec-Fetch-Site") == "cross-site" or origin not in (f"http://{host}", f"https://{host}"):
            return json_response(handler, {"error": "origin"}, 403)
        try:
            size = int(handler.headers.get("Content-Length", 0))
            if not 0 < size <= 32768 or handler.headers.get_content_type() != "application/json":
                raise ValueError
            body = json.loads(handler.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            return json_response(handler, {"error": "invalid"}, 400)
    token = session_token(handler)
    now = int(time.time())
    with database() as db:
        row = db.execute("""SELECT account.* FROM session JOIN account ON account.id=session.account_id
            WHERE session.token=? AND session.expires>?""", (token, now)).fetchone()
        if method == "GET":
            return json_response(handler, {"user": user(row) if row else None})
        if path == "/api/auth/logout":
            db.execute("DELETE FROM session WHERE token=?", (token,))
            return json_response(handler, {}, set_cookie=cookie("", 0))
        if path in ("/api/auth/password", "/api/auth/delete"):
            if not row:
                return json_response(handler, {"error":"login"}, 401)
            current = body.get("current")
            if (not isinstance(current, str) or not 8 <= len(current) <= 128 or
                    not hmac.compare_digest(hash_password(current,row["salt"]),row["password"])):
                return json_response(handler, {"error":"credentials"}, 403)
            if path.endswith("/delete"):
                if body.get("confirm") is not True:
                    return json_response(handler, {"error":"confirm"}, 400)
                db.execute("DELETE FROM session WHERE account_id=?", (row["id"],))
                db.execute("DELETE FROM account WHERE id=?", (row["id"],))
                db.commit()
                return json_response(handler, {}, set_cookie=cookie("",0))
            new = body.get("password")
            if not isinstance(new,str) or not 8 <= len(new) <= 128 or not new.strip() or new == current:
                return json_response(handler, {"error":"invalid"}, 400)
            salt = secrets.token_bytes(16)
            db.execute("UPDATE account SET password=?,salt=? WHERE id=?",
                       (hash_password(new,salt),salt,row["id"]))
            db.execute("DELETE FROM session WHERE account_id=? AND token<>?", (row["id"],token))
            db.commit()
            return json_response(handler, {})
        if path in ("/api/profile", "/api/planner"):
            if not row:
                return json_response(handler, {"error": "login"}, 401)
            if path == "/api/planner":
                try:
                    interval = best_interval(body, user(row)["sensitiveGroup"], now)
                except ValueError:
                    return json_response(handler, {"error": "invalid"}, 400)
                return json_response(handler, {"interval": interval})
            db.execute("UPDATE account SET health=? WHERE id=?", (json.dumps(profile(body.get("healthProfile"))), row["id"]))
            updated = db.execute("SELECT * FROM account WHERE id=?", (row["id"],)).fetchone()
            return json_response(handler, {"user": user(updated)})
        email, password = body.get("email"), body.get("password")
        if not isinstance(email, str) or not isinstance(password, str) or not 8 <= len(password) <= 128 or not password.strip():
            return json_response(handler, {"error": "invalid"}, 400)
        email = email.strip().casefold()
        if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            return json_response(handler, {"error": "invalid"}, 400)
        account = db.execute("SELECT * FROM account WHERE email=?", (email,)).fetchone()
        if path == "/api/auth/register":
            salt = secrets.token_bytes(16)
            try:
                cur = db.execute("INSERT INTO account (email,salt,password,health) VALUES (?,?,?,?)",
                    (email, salt, hash_password(password, salt), json.dumps(profile(body.get("healthProfile")))))
            except sqlite3.IntegrityError:
                return json_response(handler, {"error": "duplicate"}, 409)
            account = db.execute("SELECT * FROM account WHERE id=?", (cur.lastrowid,)).fetchone()
        else:
            calculated = hash_password(password, account["salt"] if account else bytes(16))
            if not account or not hmac.compare_digest(account["password"], calculated):
                return json_response(handler, {"error": "credentials"}, 401)
        raw = secrets.token_urlsafe(32)
        db.execute("DELETE FROM session WHERE expires<=? OR token=?", (now, token))
        db.execute("INSERT INTO session VALUES (?,?,?)", (hashlib.sha256(raw.encode()).hexdigest(), account["id"], now+LIFETIME))
        db.commit()
        return json_response(handler, {"user": user(account)}, set_cookie=cookie(raw, LIFETIME if body.get("remember") is True else None))


def best_interval(body, sensitive, now):
    activity = body.get("activity")
    duration = body.get("duration")
    rows = body.get("rows")
    if activity not in ("walk", "run", "cycle", "play", "stroll") or type(duration) is not int or duration not in (1, 2, 3, 4):
        raise ValueError
    if not isinstance(rows, list) or len(rows) > 72:
        raise ValueError
    sensitive = sensitive or body.get("sensitive") is True or activity == "play"
    by_hour = {}
    limits = {"aqi": (0, 1000), "temp": (-85, 65), "rain": (0, 100), "wind": (0, 300), "humidity": (0, 100)}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("at"), str):
            continue
        try:
            at = datetime.fromisoformat(row["at"])
            if at.tzinfo is None or not now <= at.timestamp() <= now + 172800:
                continue
            at = at.astimezone(timezone.utc)
        except (ValueError, OverflowError, OSError):
            continue
        if at.minute or at.second or at.microsecond:
            continue
        if not all(type(row.get(key)) in (float, int) and low <= row[key] <= high for key, (low, high) in limits.items()):
            continue
        if row["aqi"] > (150 if sensitive else 200):
            continue
        aqi_scale = 1.55 if sensitive else 1.0
        weather_cost = (abs(row["temp"] - (16 if activity == "run" else 20)) *
            (1.6 if activity == "run" else 1.1) + row["rain"] * 0.55 +
            row["wind"] * (1.1 if activity == "cycle" else 0.65) +
            max(0, row["humidity"] - 65) * (0.32 if sensitive else 0.22))
        caution = (row["aqi"] > (50 if sensitive else 100) or row["temp"] <= 0 or
            row["temp"] >= (29 if activity == "run" else 32) or row["wind"] >= (30 if activity == "cycle" else 40) or
            row["rain"] >= (45 if activity == "cycle" else 60))
        by_hour[at] = (row, aqi_scale * row["aqi"] + weather_cost, caution)
    candidates = []
    for start in by_hour:
        window = [by_hour.get(start + timedelta(hours=offset)) for offset in range(duration)]
        if any(item is None for item in window):
            continue
        scores = [item[1] for item in window]
        caution = sum(item[2] for item in window)
        worst = max(item[0]["aqi"] for item in window)
        rank = (caution, 0.65 * max(scores) + 0.35 * sum(scores) / duration, worst, start)
        candidates.append((rank, start, window))
    if not candidates:
        return None
    rank, start, window = min(candidates, key=lambda item: item[0])
    return {"start": start.isoformat(), "end": (start + timedelta(hours=duration)).isoformat(),
        "worstAqi": rank[2], "caution": bool(rank[0]), "sensitive": sensitive,
        "rows": [{key: item[0][key] for key in ("at", *limits)} for item in window]}

