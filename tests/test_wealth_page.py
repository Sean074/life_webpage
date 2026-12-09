"""The Wealth page end to end: balance updates must leave a dated record behind."""
import re
import sqlite3
from datetime import date

import pytest

from app.auth import hash_password
from app.services import today as today_svc
from app.services import wealth as wealth_svc

TODAY = date(2026, 12, 9)


def _run(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(sql, params).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


@pytest.fixture
def admin(app_env, monkeypatch, tmp_path, request):
    """A logged-in admin on a fixed day, with no finance.csv and empty wealth tables."""
    monkeypatch.setattr(wealth_svc, "FINANCE_CSV", tmp_path / "finance.csv")
    monkeypatch.setattr(today_svc, "local_today", lambda: TODAY)
    client = request.getfixturevalue("client")
    for table in ("wealth_accounts", "wealth_snapshots"):
        _run(app_env, f"DELETE FROM {table}")
    _run(app_env, "INSERT OR REPLACE INTO users (username, password_hash, role) VALUES (?, ?, ?)",
         ("wealthadmin", hash_password("a long password"), "admin"))
    token = _token(client, "/login")
    r = client.post("/login", data={"username": "wealthadmin", "password": "a long password", "csrf_token": token})
    assert r.status_code == 303
    return client


def _token(client, path="/wealth"):
    page = client.get(path)
    assert page.status_code == 200
    return re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', page.text).group(1)


def test_page_renders_with_no_accounts(admin):
    html = admin.get("/wealth").text
    # every chart's hover text goes through the date formatter (x values are timestamps)
    assert html.count("tooltip: { callbacks: { label: dateLabel } }") == 2
    assert "Net worth" in html
    assert "Balances as of" not in html


def test_balance_updates_record_dated_snapshots(admin, app_env):
    token = _token(admin)
    for name, balance in (("Savings", "1000"), ("Loan", "-250")):
        r = admin.post("/wealth/accounts", data={
            "csrf_token": token, "name": name, "balance": balance, "type": "savings",
            "institution": "", "last_updated": "2026-11-30"})
        assert r.status_code == 303
    # both accounts carry the same date, so the second save replaces that day's figure
    assert _run(app_env, "SELECT date, net_worth FROM wealth_snapshots") == [("2026-11-30", 750.0)]

    ids = dict(_run(app_env, "SELECT name, id FROM wealth_accounts"))
    r = admin.post("/wealth/accounts/bulk-update", data={
        "csrf_token": token, "last_updated": "2026-12-09",
        f"balance_{ids['Savings']}": "1500", f"balance_{ids['Loan']}": "-200"})
    assert r.status_code == 303
    # the old figure is kept and the new one added: 1,500 - 200 = 1,300
    assert _run(app_env, "SELECT date, net_worth FROM wealth_snapshots ORDER BY date") == [
        ("2026-11-30", 750.0), ("2026-12-09", 1300.0)]

    html = admin.get("/wealth").text
    assert "Balances as of 9 Dec 2026" in html
    assert '"date": "2026-11-30"' in html and '"date": "2026-12-09"' in html   # both reach the charts


def test_todays_dollars_view_is_opt_in(admin):
    default = admin.get("/wealth").text
    assert "<strong>future dollars</strong>" in default
    assert 'href="/wealth?dollars=today#projection-view"' in default
    adjusted = admin.get("/wealth?dollars=today").text
    assert "<strong>today's dollars</strong>" in adjusted or "<strong>today&#39;s dollars</strong>" in adjusted
    # an unknown value falls back to the default view
    assert "<strong>future dollars</strong>" in admin.get("/wealth?dollars=euros").text


_ASSUMPTIONS = {
    "annual_salary": "100000", "annual_spending": "60000", "salary_growth_rate": "0.02",
    "inflation_rate": "0.03", "investment_return_rate": "0.06", "cash_return_rate": "0.02",
    "retirement_year": "2035", "retirement_spending_adj": "0.8", "retirement_income": "24000",
    "retirement_tax_rate": "0.15", "horizon_year": "2060", "retirement_income_start_year": "2038",
}


def test_assumptions_are_validated_and_saved(admin, app_env):
    token = _token(admin)
    for name, bad in (("investment_return_rate", "6"), ("retirement_tax_rate", "15"), ("inflation_rate", "3.5")):
        r = admin.post("/wealth/projection", data={"csrf_token": token, **_ASSUMPTIONS, name: bad})
        assert r.status_code == 400
    assert admin.post("/wealth/projection", data={"csrf_token": token, **_ASSUMPTIONS}).status_code == 303
    assert _run(app_env, "SELECT cash_return_rate, retirement_income, retirement_tax_rate, "
                         "retirement_year FROM wealth_projection_params") == [(0.02, 24000.0, 0.15, 2035)]
    html = admin.get("/wealth").text
    assert 'name="retirement_income" value="24000.0"' in html
    assert "from 2038 a pension of $24,000 a year" in html

