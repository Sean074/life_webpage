from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent.parent / "data" / "app.db"
MIGRATION = Path(__file__).parent.parent.parent / "migrations" / "007_expenses.sql"


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = _connect()
    conn.executescript(MIGRATION.read_text())
    conn.commit()
    conn.close()


def get_transactions() -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM transactions ORDER BY date DESC, id DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def add_transaction(date: str, amount: float, description: str,
                    category: str, account: str, type_: str) -> int:
    conn = _connect()
    try:
        cur = conn.execute(
            "INSERT INTO transactions (date, amount, description, category, account, type) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (date, amount, description, category, account, type_),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def update_transaction(id: int, date: str, amount: float, description: str,
                       category: str, account: str, type_: str) -> None:
    conn = _connect()
    try:
        conn.execute(
            "UPDATE transactions SET date=?, amount=?, description=?, "
            "category=?, account=?, type=? WHERE id=?",
            (date, amount, description, category, account, type_, id),
        )
        conn.commit()
    finally:
        conn.close()


def delete_transaction(id: int) -> None:
    conn = _connect()
    try:
        conn.execute("DELETE FROM transactions WHERE id=?", (id,))
        conn.commit()
    finally:
        conn.close()


def get_categories(active_only: bool = False) -> list[dict]:
    """All categories by name, or only those offered on entry forms (discretionary first)."""
    conn = _connect()
    try:
        if active_only:
            sql = ("SELECT * FROM expense_categories WHERE active = 1 "
                   "ORDER BY discretionary DESC, name")
        else:
            sql = "SELECT * FROM expense_categories ORDER BY name"
        return [dict(r) for r in conn.execute(sql).fetchall()]
    finally:
        conn.close()


def add_category(name: str) -> None:
    conn = _connect()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO expense_categories (name) VALUES (?)", (name,)
        )
        conn.commit()
    finally:
        conn.close()


def delete_category(id: int) -> None:
    conn = _connect()
    try:
        conn.execute("DELETE FROM expense_categories WHERE id=?", (id,))
        conn.commit()
    finally:
        conn.close()


def get_monthly_totals() -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute("""
            SELECT
                strftime('%Y-%m', date) AS month,
                SUM(amount)             AS total
            FROM transactions
            WHERE type = 'debit'
            GROUP BY month
            ORDER BY month
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_category_totals() -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute("""
            SELECT category, SUM(amount) AS total
            FROM transactions
            WHERE type = 'debit'
            GROUP BY category
            ORDER BY total DESC
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_monthly_by_category() -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute("""
            SELECT
                strftime('%Y-%m', date) AS month,
                category,
                SUM(amount)             AS total
            FROM transactions
            WHERE type = 'debit'
            GROUP BY month, category
            ORDER BY month, category
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_today_total(date: str) -> float:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE type='debit' AND date=?",
            (date,),
        ).fetchone()
        return float(row[0])
    finally:
        conn.close()


def get_month_total(year: int, month: int) -> float:
    conn = _connect()
    try:
        month_str = f"{year:04d}-{month:02d}"
        row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE type='debit' AND strftime('%Y-%m', date)=?",
            (month_str,),
        ).fetchone()
        return float(row[0])
    finally:
        conn.close()


def get_summary() -> dict:
    conn = _connect()
    try:
        row = conn.execute("""
            SELECT
                SUM(CASE WHEN date >= date('now', '-6 months') THEN amount ELSE 0 END) / 182.0 AS avg_daily_6mo,
                SUM(CASE WHEN date >= date('now', '-30 days')  THEN amount ELSE 0 END) / 30.0  AS avg_daily_30d,
                SUM(CASE WHEN strftime('%Y-%m', date) = strftime('%Y-%m', 'now')              THEN amount ELSE 0 END) AS month_0,
                SUM(CASE WHEN strftime('%Y-%m', date) = strftime('%Y-%m', 'now', '-1 month')  THEN amount ELSE 0 END) AS month_1,
                SUM(CASE WHEN strftime('%Y-%m', date) = strftime('%Y-%m', 'now', '-2 months') THEN amount ELSE 0 END) AS month_2
            FROM transactions
            WHERE type = 'debit'
        """).fetchone()
        d = dict(row) if row else {}
        return {k: (v or 0.0) for k, v in d.items()}
    finally:
        conn.close()


def get_transactions_on(date: str) -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM transactions WHERE date = ? ORDER BY id DESC", (date,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_discretionary_total(start: str, end: str) -> float:
    """Spend in discretionary categories for start <= date < end (ISO dates)."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COALESCE(SUM(t.amount), 0) FROM transactions t "
            "JOIN expense_categories c ON c.name = t.category "
            "WHERE t.type = 'debit' AND c.discretionary = 1 "
            "AND t.date >= ? AND t.date < ?",
            (start, end),
        ).fetchone()
        return float(row[0])
    finally:
        conn.close()


def get_discretionary_by_day(start: str, end: str) -> list[dict]:
    """Discretionary spend per day (`date`, `total`) for start <= date < end (ISO dates)."""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT t.date AS date, SUM(t.amount) AS total FROM transactions t "
            "JOIN expense_categories c ON c.name = t.category "
            "WHERE t.type = 'debit' AND c.discretionary = 1 "
            "AND t.date >= ? AND t.date < ? "
            "GROUP BY t.date ORDER BY t.date",
            (start, end),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


_BUDGET_KEY = "discretionary_monthly_budget"


def get_monthly_budget() -> float | None:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (_BUDGET_KEY,)
        ).fetchone()
        return float(row[0]) if row else None
    finally:
        conn.close()


def set_monthly_budget(amount: float | None) -> None:
    """Store the monthly discretionary budget; None clears it."""
    conn = _connect()
    try:
        if amount is None:
            conn.execute("DELETE FROM settings WHERE key = ?", (_BUDGET_KEY,))
        else:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (_BUDGET_KEY, repr(float(amount))),
            )
        conn.commit()
    finally:
        conn.close()
