from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent.parent / "data" / "app.db"
MIGRATION = Path(__file__).parent.parent.parent / "migrations" / "006_health.sql"


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = _connect()
    conn.executescript(MIGRATION.read_text())
    conn.commit()
    conn.close()


def get_records() -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM health_records ORDER BY date DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_weekly_averages() -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute("""
            SELECT
                MIN(date)              AS week_start,
                AVG(meals_cooked)      AS avg_meals,
                AVG(exercise_hours)    AS avg_exercise,
                AVG(drinks)            AS avg_drinks,
                AVG(art_hours)         AS avg_art,
                AVG(read_hours)        AS avg_read,
                AVG(tv_hours)          AS avg_tv
            FROM health_records
            GROUP BY strftime('%Y-%W', date)
            ORDER BY week_start
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_recent_summary(days: int = 7) -> dict:
    conn = _connect()
    try:
        row = conn.execute("""
            SELECT
                AVG(meals_cooked)   AS avg_meals,
                AVG(exercise_hours) AS avg_exercise,
                AVG(drinks)         AS avg_drinks,
                AVG(art_hours)      AS avg_art,
                AVG(read_hours)     AS avg_read,
                AVG(tv_hours)       AS avg_tv
            FROM health_records
            WHERE date >= date('now', ?)
        """, (f"-{days} days",)).fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()


def upsert_record(date: str, meals_cooked: int, exercise_hours: float,
                  drinks: int, art_hours: float, read_hours: float,
                  tv_hours: float = 0) -> int:
    conn = _connect()
    try:
        cur = conn.execute("""
            INSERT INTO health_records
                (date, meals_cooked, exercise_hours, drinks, art_hours, read_hours, tv_hours)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                meals_cooked   = excluded.meals_cooked,
                exercise_hours = excluded.exercise_hours,
                drinks         = excluded.drinks,
                art_hours      = excluded.art_hours,
                read_hours     = excluded.read_hours,
                tv_hours       = excluded.tv_hours
        """, (date, meals_cooked, exercise_hours, drinks, art_hours, read_hours, tv_hours))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_record(date: str) -> dict | None:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM health_records WHERE date = ?", (date,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_records_between(start: str, end: str) -> list[dict]:
    """Records for start <= date <= end (ISO dates)."""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM health_records WHERE date >= ? AND date <= ? ORDER BY date",
            (start, end),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def upsert_core(date: str, exercise_hours: float, drinks: int, tv_hours: float) -> None:
    """Save the three measures the Today page asks for.

    On an existing row the other columns (meals, art, reading) are left alone.
    """
    conn = _connect()
    try:
        conn.execute("""
            INSERT INTO health_records (date, exercise_hours, drinks, tv_hours)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                exercise_hours = excluded.exercise_hours,
                drinks         = excluded.drinks,
                tv_hours       = excluded.tv_hours
        """, (date, exercise_hours, drinks, tv_hours))
        conn.commit()
    finally:
        conn.close()


def raise_exercise(date: str, hours: float) -> None:
    """Bring a logged day's exercise up to `hours`. Never lowers it, and never creates a record."""
    conn = _connect()
    try:
        conn.execute("UPDATE health_records SET exercise_hours = ? WHERE date = ? AND exercise_hours < ?",
                     (hours, date, hours))
        conn.commit()
    finally:
        conn.close()
