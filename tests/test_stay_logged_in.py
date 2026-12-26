"""Session length, "Stay logged in on this device", and signing devices out."""
import re
import sqlite3
import time

import pyotp
import pytest
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner

from app import auth
from app.routes import auth_routes

DAY = 86400
PASSWORD = "a long password"
SECRET = "JBSWY3DPEHPK3PXP"


@pytest.fixture
def clock(monkeypatch):
    """Moves the signer's clock, which is what decides when a session has expired."""
    state = {"offset": 0}
    real = time.time
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: int(real() + state["offset"]))
    monkeypatch.setattr(auth_routes, "_failures", {})
    return state


@pytest.fixture
def user(app_env):
    conn = sqlite3.connect(app_env)
    conn.execute("DELETE FROM users WHERE username = 'stay'")
    conn.execute("INSERT INTO users (username, password_hash, role, totp_secret, totp_enabled) VALUES (?, ?, 'admin', ?, 1)",
                 ("stay", auth.hash_password(PASSWORD), SECRET))
    conn.commit()
    conn.close()


def _token(page):
    return re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', page.text).group(1)


def _login(c, stay=False, code=None, password=PASSWORD):
    r = c.post("/login", data={"username": "stay", "password": password, "csrf_token": _token(c.get("/login"))})
    assert r.headers["location"] == "/login/2fa"
    page = c.get("/login/2fa")
    assert 'name="stay"' in page.text and "checked" not in page.text
    data = {"code": code or pyotp.TOTP(SECRET).now(), "csrf_token": _token(page)}
    if stay:
        data["stay"] = "1"
    return c.post("/login/2fa", data=data)


def _in(c):
    return c.get("/wealth").status_code == 200


def _max_age(r):
    cookie = next(h for h in r.headers.get_list("set-cookie") if h.startswith("session="))
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    return int(re.search(r"Max-Age=(\d+)", cookie).group(1))


def test_password_change_works_and_signs_out_other_devices(client, user, clock):
    from app.main import app
    phone = TestClient(app, follow_redirects=False)
    _login(client)
    _login(phone)
    assert _in(client) and _in(phone)
    r = client.post("/admin/account/password", data={
        "current_password": PASSWORD, "new_password": "another password", "confirm_password": "another password",
        "csrf_token": _token(client.get("/admin/account"))})
    assert r.status_code == 303
    assert _in(client) and not _in(phone)


def test_default_login_lasts_seven_days(client, user, clock):
    assert _max_age(_login(client)) == 7 * DAY
    cookie = client.cookies["session"]
    clock["offset"] = 7 * DAY - 60
    assert _in(client)
    clock["offset"] = 7 * DAY + 60
    client.cookies.set("session", cookie)       # a browser that kept the cookie anyway
    assert not _in(client)


def test_ticked_login_lasts_ninety_days(client, user, clock):
    assert _max_age(_login(client, stay=True)) == 90 * DAY
    clock["offset"] = 90 * DAY - 60
    assert _in(client)
    clock["offset"] = 90 * DAY + 60
    assert not _in(client)


def test_short_cookie_cannot_be_made_long(client, user, clock):
    _login(client)
    value, stamp, sig = client.cookies["session"].strip('"').rsplit(".", 2)
    client.cookies.clear()
    client.cookies.set("session", f"{value}:stay.{stamp}.{sig}")
    assert not _in(client)


def test_cookies_from_before_this_change_still_work(client, user, clock, app_env):
    conn = sqlite3.connect(app_env)
    uid, version = conn.execute("SELECT id, session_version FROM users WHERE username = 'stay'").fetchone()
    conn.close()
    client.cookies.set("session", auth._signer().sign(f"{uid}:{version}").decode())
    assert _in(client)


def test_log_out_all_devices(client, user, clock):
    from app.main import app
    phone = TestClient(app, follow_redirects=False)
    _login(phone, stay=True)
    _login(client)
    page = client.get("/admin/account")
    assert client.post("/admin/account/logout-all", data={"csrf_token": "wrong"}).status_code == 400
    assert _in(phone)
    r = client.post("/admin/account/logout-all", data={"csrf_token": _token(page)})
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert not _in(client) and not _in(phone)
    assert _login(client).status_code == 303 and _in(client)


def test_password_change_keeps_a_long_session_long(client, user, clock):
    _login(client, stay=True)
    r = client.post("/admin/account/password", data={
        "current_password": PASSWORD, "new_password": "another password", "confirm_password": "another password",
        "csrf_token": _token(client.get("/admin/account"))})
    assert _max_age(r) == 90 * DAY


def test_neighbouring_codes_accepted_older_ones_refused():
    if time.time() % 30 > 27:       # do not let the code roll over halfway through
        time.sleep(3.5)
    now, totp = int(time.time()), pyotp.TOTP(SECRET)
    assert auth.verify_totp(SECRET, f" {totp.at(now)} ")
    assert [auth.verify_totp(SECRET, totp.at(now + 30 * n)) for n in (-2, -1, 0, 1, 2)] == [False, True, True, True, False]


def test_wrong_code_keeps_the_box_ticked(client, user, clock):
    r = _login(client, stay=True, code="000000")
    assert r.status_code == 401 and "checked" in r.text and not _in(client)
