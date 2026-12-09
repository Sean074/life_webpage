"""Today page: budget arithmetic, input validation, and the log forms end to end."""
import re
import sqlite3
from datetime import date, timedelta

import pytest

from app.auth import hash_password
from app.services import today as svc


# --- service: pure logic ------------------------------------------------------

def test_budget_status_under_budget():
    # 20 Nov: 30-day month, so 11 days remain counting today. 400 - 180 = 220 left, 20/day.
    s = svc.budget_status(date(2026, 11, 20), 400.0, 180.0)
    assert s["left"] == pytest.approx(220.0)
    assert s["days_left"] == 11
    assert s["per_day"] == pytest.approx(20.0)
    assert s["pct"] == 45
    assert s["over"] is False


def test_budget_status_over_budget():
    s = svc.budget_status(date(2026, 12, 31), 400.0, 450.0)
    assert s["over"] is True
    assert s["left"] == pytest.approx(-50.0)
    assert s["pct"] == 100          # bar is capped
    assert s["per_day"] == 0
    assert s["days_left"] == 1      # last day of the month still counts


def test_budget_status_without_budget():
    s = svc.budget_status(date(2026, 12, 8), None, 75.0)
    assert s["budget"] is None
    assert s["spent"] == 75.0
    assert "left" not in s


def test_month_bounds_wraps_december():
    assert svc.month_bounds(date(2026, 12, 8)) == (date(2026, 12, 1), date(2027, 1, 1))


def test_selected_day_only_accepts_the_tracker_window():
    today = date(2026, 12, 8)
    assert svc.selected_day("2026-12-02", today) == date(2026, 12, 2)   # 6 days back
    assert svc.selected_day("2026-12-01", today) == today               # too old
    assert svc.selected_day("2026-12-09", today) == today               # future
    assert svc.selected_day("not-a-date", today) == today
    assert svc.selected_day(None, today) == today


def test_snap_picks_the_nearest_preset():
    assert svc.snap(0.25, svc.EXERCISE_OPTIONS) == 0.5   # tie goes up
    assert svc.snap(2.5, svc.EXERCISE_OPTIONS) == 1.5    # above the top preset
    assert svc.snap(7, svc.DRINK_OPTIONS) == 4
    assert svc.snap(0, svc.TV_OPTIONS) == 0


def test_validate_health_rejects_values_that_are_not_presets():
    today = date(2026, 12, 8)
    assert svc.validate_health("2026-12-08", "0.5", "2", "3.0", today) == ("2026-12-08", 0.5, 2, 3.0)
    with pytest.raises(ValueError):
        svc.validate_health("2026-12-08", "0.75", "2", "3.0", today)
    with pytest.raises(ValueError):
        svc.validate_health("2026-12-09", "0.5", "2", "3.0", today)   # future
    with pytest.raises(ValueError):
        svc.validate_health("2026-12-08", "0.5", "nan", "3.0", today)


def test_validate_expense():
    cats = [{"name": "eating out"}, {"name": "essentials"}]
    assert svc.validate_expense("2026-12-08", 12.345, "eating out", cats) == ("2026-12-08", 12.35, "eating out")
    for bad_amount in (0, -1, float("nan"), float("inf"), 2_000_000):
        with pytest.raises(ValueError):
            svc.validate_expense("2026-12-08", bad_amount, "eating out", cats)
    with pytest.raises(ValueError):
        svc.validate_expense("2026-12-08", 5, "other", cats)
    with pytest.raises(ValueError):
        svc.validate_expense("8 Dec", 5, "eating out", cats)


def test_local_today_uses_app_timezone(monkeypatch):
    monkeypatch.setenv("APP_TIMEZONE", "Pacific/Kiritimati")   # UTC+14
    ahead = svc.local_today()
    monkeypatch.setenv("APP_TIMEZONE", "Pacific/Pago_Pago")    # UTC-11
    behind = svc.local_today()
    assert ahead - behind == timedelta(days=1)
    monkeypatch.setenv("APP_TIMEZONE", "Not/AZone")
    assert svc.local_today() == date.today()                   # bad name falls back


# --- pages and forms ----------------------------------------------------------

TODAY = date(2026, 12, 8)


def _query(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _execute(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def admin(client, app_env, monkeypatch):
    """A logged-in admin client on a fixed day, with empty expense/health/budget tables."""
    monkeypatch.setattr(svc, "local_today", lambda: TODAY)
    for table in ("transactions", "health_records", "settings"):
        _execute(app_env, f"DELETE FROM {table}")
    _execute(app_env, "INSERT OR REPLACE INTO users (username, password_hash, role) VALUES (?, ?, ?)",
             ("todayadmin", hash_password("a long password"), "admin"))
    page = client.get("/login")
    token = re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', page.text).group(1)
    r = client.post("/login", data={"username": "todayadmin", "password": "a long password", "csrf_token": token})
    assert r.status_code == 303
    return client


def _token(client, path="/today"):
    page = client.get(path)
    assert page.status_code == 200
    return re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', page.text).group(1)


def test_migration_leaves_five_entry_categories(app_env):
    rows = _query(app_env, "SELECT name, discretionary FROM expense_categories WHERE active = 1 ORDER BY name")
    assert rows == [("eating out", 1), ("entertainment", 1), ("essentials", 0), ("hobbies", 1), ("shopping", 1)]
    # retired ones are hidden, not deleted
    assert _query(app_env, "SELECT active FROM expense_categories WHERE name = 'other'") == [(0,)]


def test_page_offers_the_entry_categories_and_presets(admin):
    html = admin.get("/today").text
    for name in ("eating out", "entertainment", "shopping", "hobbies", "essentials"):
        assert f'value="{name}"' in html
    assert 'value="other"' not in html
    assert 'name="description"' not in html and 'name="account"' not in html
    assert 'name="meals_cooked"' not in html
    assert f'name="txn_date" value="{TODAY.isoformat()}"' in html
    assert "no budget set" in html
    assert "checked" not in html          # an unlogged day pre-selects nothing


def test_log_expense_and_budget_readout(admin, app_env):
    token = _token(admin)
    for amount, category in (("30", "eating out"), ("20.50", "hobbies"), ("100", "essentials")):
        r = admin.post("/today/expense", data={
            "csrf_token": token, "txn_date": TODAY.isoformat(), "amount": amount, "category": category})
        assert r.status_code == 303 and r.headers["location"] == "/today"
    # last month's spending must not count toward this month's budget
    _execute(app_env, "INSERT INTO transactions (date, amount, category) VALUES ('2026-11-30', 999, 'eating out')")

    assert _query(app_env, "SELECT amount, description, account, type FROM transactions "
                           "WHERE date = ? AND category = 'hobbies'", (TODAY.isoformat(),)) == [(20.5, "", "", "debit")]

    r = admin.post("/today/budget", data={"csrf_token": token, "amount": "200"})
    assert r.status_code == 303

    html = admin.get("/today").text
    # discretionary = 30 + 20.50; essentials excluded. 200 - 50.50 = 149.50 over 24 days (8-31 Dec).
    assert "$50 <span" in html or "$51 <span" in html
    assert "of $200" in html
    assert "/day for 24 days" in html
    assert "$150.50 today" in html        # all spending includes essentials


def test_delete_expense_from_today(admin, app_env):
    token = _token(admin)
    admin.post("/today/expense", data={
        "csrf_token": token, "txn_date": TODAY.isoformat(), "amount": "12", "category": "shopping"})
    (txn_id,), = _query(app_env, "SELECT id FROM transactions")
    r = admin.post(f"/today/expense/{txn_id}/delete", data={"csrf_token": token, "day": TODAY.isoformat()})
    assert r.status_code == 303
    assert _query(app_env, "SELECT COUNT(*) FROM transactions") == [(0,)]


def test_expense_rejects_bad_input(admin, app_env):
    token = _token(admin)
    base = {"csrf_token": token, "txn_date": TODAY.isoformat(), "amount": "5", "category": "shopping"}
    assert admin.post("/today/expense", data={**base, "category": "other"}).status_code == 400
    assert admin.post("/today/expense", data={**base, "amount": "0"}).status_code == 400
    assert admin.post("/today/expense", data={**base, "amount": "nan"}).status_code == 400
    assert admin.post("/today/expense", data={**base, "csrf_token": "wrong"}).status_code == 400
    assert _query(app_env, "SELECT COUNT(*) FROM transactions") == [(0,)]


def test_log_health_keeps_untracked_columns_and_prefills(admin, app_env):
    day = (TODAY - timedelta(days=1)).isoformat()
    _execute(app_env, "INSERT INTO health_records (date, meals_cooked, exercise_hours, drinks, art_hours, "
                      "read_hours, tv_hours) VALUES (?, 2, 0.25, 6, 1.5, 0.75, 0)", (day,))

    # older free-typed values pre-select the nearest button
    html = admin.get(f"/today?date={day}").text
    assert re.search(r'name="exercise_hours"[^>]*value="0\.5"\s+checked', html)
    assert re.search(r'name="drinks"[^>]*value="4"\s+checked', html)
    assert re.search(r'name="tv_hours"[^>]*value="0\.0"\s+checked', html)

    token = _token(admin)
    r = admin.post("/today/health", data={
        "csrf_token": token, "record_date": day, "exercise_hours": "1.0", "drinks": "1", "tv_hours": "2.0"})
    assert r.status_code == 303 and r.headers["location"] == f"/today?date={day}"

    assert _query(app_env, "SELECT meals_cooked, exercise_hours, drinks, art_hours, read_hours, tv_hours "
                           "FROM health_records WHERE date = ?", (day,)) == [(2, 1.0, 1, 1.5, 0.75, 2.0)]

    html = admin.get("/today").text
    assert "not logged" in html           # today itself is still empty
    assert ">1h<" in html and ">2h<" in html


def test_health_rejects_bad_input(admin, app_env):
    token = _token(admin)
    base = {"csrf_token": token, "record_date": TODAY.isoformat(),
            "exercise_hours": "0.5", "drinks": "0", "tv_hours": "0.0"}
    assert admin.post("/today/health", data={**base, "drinks": "9"}).status_code == 400
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    assert admin.post("/today/health", data={**base, "record_date": tomorrow}).status_code == 400
    assert _query(app_env, "SELECT COUNT(*) FROM health_records") == [(0,)]


def test_non_admin_sees_no_forms_and_cannot_post(client, app_env, monkeypatch):
    monkeypatch.setattr(svc, "local_today", lambda: TODAY)
    _execute(app_env, "DELETE FROM settings")
    _execute(app_env, "INSERT OR REPLACE INTO users (username, password_hash, role) VALUES (?, ?, ?)",
             ("todayviewer", hash_password("a long password"), "user"))
    page = client.get("/login")
    token = re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', page.text).group(1)
    client.post("/login", data={"username": "todayviewer", "password": "a long password", "csrf_token": token})

    page = client.get("/today")
    assert page.status_code == 200
    assert "Last 7 days" in page.text
    assert "<form" not in page.text
    token = re.search(r'name="csrf_token"', page.text)
    assert token is None                  # no form, so no token on the page
    client.cookies.set("csrf_token", "abc")
    client.post("/today/budget", data={"csrf_token": "abc", "amount": "5"})
    assert _query(app_env, "SELECT COUNT(*) FROM settings") == [(0,)]


# --- trends -------------------------------------------------------------------

def _days(start: date, count: int, exercise: float, drinks: int, tv: float) -> list[dict]:
    return [{"date": (start + timedelta(days=i)).isoformat(), "exercise_hours": exercise,
             "drinks": drinks, "tv_hours": tv} for i in range(count)]


def test_week_start_is_monday():
    assert TODAY.weekday() == 1                                   # 8 Dec 2026 is a Tuesday
    assert svc.week_start(TODAY) == date(2026, 12, 7)
    assert svc.week_start(date(2026, 12, 13)) == date(2026, 12, 7)   # Sunday closes the week
    assert svc.week_start(date(2026, 12, 14)) == date(2026, 12, 14)
    assert svc.trend_start(TODAY) == date(2026, 10, 19)           # 7 weeks before 7 Dec


def test_weekly_trends_totals_and_directions():
    records = (
        _days(date(2026, 10, 18), 1, 9, 9, 9)          # the day before the window: ignored
        + _days(date(2026, 11, 16), 5, 1.0, 1, 1.0)    # 5 of 7 days logged
        + _days(date(2026, 11, 23), 7, 1.0, 2, 0.0)    # full week: 7h, 14 drinks, no TV
        + _days(date(2026, 11, 30), 7, 0.5, 1, 1.0)    # full week: 3.5h, 7 drinks, 7h TV
        + _days(date(2026, 12, 7), 2, 0.5, 0, 2.0)     # this week so far: Mon + Tue
    )
    spend = [
        {"date": "2026-11-23", "total": 80.0},
        {"date": "2026-11-30", "total": 40.0},
        {"date": "2026-12-06", "total": 10.0},         # Sunday belongs to the week of 30 Nov
        {"date": "2026-12-08", "total": 25.0},
    ]
    rows = svc.weekly_trends(TODAY, records, spend)
    assert [r["label"] for r in rows] == [
        "This week", "30 Nov", "23 Nov", "16 Nov", "9 Nov", "2 Nov", "26 Oct", "19 Oct"]

    this_week, last_week, week_23, week_16, week_9 = rows[:5]

    assert (this_week["exercise"], this_week["drinks"], this_week["tv"]) == ("1h", "0", "4h")
    assert this_week["logged"] == "2/2"                # only two days of this week have happened
    assert this_week["spend"] == pytest.approx(25.0)
    assert this_week["exercise_dir"] == this_week["spend_dir"] == ""   # week not over: no arrows

    assert (last_week["exercise"], last_week["drinks"], last_week["tv"]) == ("3.5h", "7", "7h")
    assert last_week["logged"] == "7/7"
    assert last_week["spend"] == pytest.approx(50.0)
    assert (last_week["exercise_dir"], last_week["drinks_dir"], last_week["tv_dir"]) == ("down", "down", "up")
    assert last_week["spend_dir"] == "down"            # 50 against 80

    assert (week_23["exercise"], week_23["drinks"], week_23["tv"]) == ("7h", "14", "0")
    # the week before has only 5 days logged, so a health comparison would mislead
    assert (week_23["exercise_dir"], week_23["drinks_dir"], week_23["tv_dir"]) == ("", "", "")
    assert week_23["spend_dir"] == "up"                # 80 against 0

    assert week_16["logged"] == "5/7" and week_16["drinks"] == "5"
    assert week_9["has_log"] is False and week_9["logged"] == "0/7"
    assert rows[-1]["spend_dir"] == ""                 # oldest week has nothing before it


def test_month_history_measures_against_current_budget():
    spent = {"2027-01-01": 120.0, "2026-12-01": 260.0, "2026-11-01": 200.0}
    calls = []

    def spend_between(start, end):
        calls.append((start, end))
        return spent.get(start, 0.0)

    rows = svc.month_history(date(2027, 1, 15), 200.0, spend_between)
    assert [r["label"] for r in rows] == [
        "Jan 2027", "Dec 2026", "Nov 2026", "Oct 2026", "Sep 2026", "Aug 2026"]
    assert calls[:3] == [("2027-01-01", "2027-02-01"), ("2026-12-01", "2027-01-01"),
                         ("2026-11-01", "2026-12-01")]
    assert [r["diff"] for r in rows[:3]] == [pytest.approx(80.0), pytest.approx(-60.0), pytest.approx(0.0)]
    assert rows[0]["current"] is True and rows[1]["current"] is False

    assert all(r["diff"] is None for r in svc.month_history(date(2027, 1, 15), None, spend_between))


def test_page_shows_trends(admin, app_env):
    token = _token(admin)
    admin.post("/today/budget", data={"csrf_token": token, "amount": "200"})
    # last full week (30 Nov - 6 Dec): one discretionary and one essentials expense
    _execute(app_env, "INSERT INTO transactions (date, amount, category) VALUES ('2026-12-02', 60, 'eating out')")
    _execute(app_env, "INSERT INTO transactions (date, amount, category) VALUES ('2026-12-02', 500, 'essentials')")
    _execute(app_env, "INSERT INTO transactions (date, amount, category) VALUES ('2026-11-10', 230, 'shopping')")
    _execute(app_env, "INSERT INTO health_records (date, exercise_hours, drinks, tv_hours) "
                      "VALUES ('2026-12-03', 1.5, 3, 2)")

    html = admin.get("/today").text
    assert "Last 8 weeks" in html and "Last 6 months" in html
    row = re.search(r"<td>30 Nov</td>(.*?)</tr>", html, re.S).group(1)
    assert ">1.5h<" in row and ">3<" in row and ">2h<" in row and ">1/7<" in row
    assert "$60<" in row                               # essentials are not counted
    december = re.search(r"<td>Dec 2026.*?</tr>", html, re.S).group(0)
    assert "$60<" in december and "$140 under" in december
    november = re.search(r"<td>Nov 2026.*?</tr>", html, re.S).group(0)
    assert "$230<" in november and "! $30 over" in november


@pytest.mark.parametrize("path", ["/expenses", "/health", "/wealth", "/blog/new"])
def test_other_pages_default_to_the_app_timezone_day(admin, path):
    # These forms used the server clock (UTC) or the browser's date, so they could
    # disagree with /today by a day. All of them now offer the APP_TIMEZONE day.
    page = admin.get(path)
    assert page.status_code == 200
    assert f'value="{TODAY.isoformat()}"' in page.text

