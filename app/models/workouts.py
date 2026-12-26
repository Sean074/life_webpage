from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent.parent / "data" / "app.db"


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_log(workout: str, date: str) -> dict[str, dict]:
    """What was done on a day: {exercise: {"sets", "amount"}}."""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT exercise, sets, amount FROM workout_log WHERE workout = ? AND date = ?",
            (workout, date),
        ).fetchall()
        return {r["exercise"]: {"sets": r["sets"], "amount": r["amount"]} for r in rows}
    finally:
        conn.close()


def save_entries(workout: str, date: str, entries: dict[str, tuple[int, int] | None]) -> None:
    """Store {exercise: (sets, amount)}; None removes that exercise from the day."""
    conn = _connect()
    try:
        for exercise, entry in entries.items():
            if entry is None:
                conn.execute("DELETE FROM workout_log WHERE date = ? AND workout = ? AND exercise = ?",
                             (date, workout, exercise))
                continue
            conn.execute("""
                INSERT INTO workout_log (date, workout, exercise, sets, amount) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(date, workout, exercise) DO UPDATE SET
                    sets = excluded.sets, amount = excluded.amount
            """, (date, workout, exercise, *entry))
        conn.commit()
    finally:
        conn.close()


def get_recent_log(workout: str, days: int) -> list[dict]:
    """Rows for the most recent `days` dates that have any, newest date first."""
    conn = _connect()
    try:
        rows = conn.execute("""
            SELECT date, exercise, sets, amount FROM workout_log
            WHERE workout = ? AND date IN (
                SELECT DISTINCT date FROM workout_log WHERE workout = ? ORDER BY date DESC LIMIT ?)
            ORDER BY date DESC, id
        """, (workout, workout, days)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def set_finished(workout: str, date: str, finished: bool) -> None:
    conn = _connect()
    try:
        if finished:
            conn.execute("INSERT INTO workout_finished (date, workout) VALUES (?, ?) ON CONFLICT DO NOTHING",
                         (date, workout))
        else:
            conn.execute("DELETE FROM workout_finished WHERE date = ? AND workout = ?", (date, workout))
        conn.commit()
    finally:
        conn.close()


def finished_on(date: str) -> set[str]:
    """The workouts marked finished on a day."""
    conn = _connect()
    try:
        rows = conn.execute("SELECT workout FROM workout_finished WHERE date = ?", (date,)).fetchall()
        return {r["workout"] for r in rows}
    finally:
        conn.close()


def get_targets(workout: str) -> dict[str, tuple[int, int]]:
    conn = _connect()
    try:
        rows = conn.execute("SELECT exercise, first, second FROM workout_targets WHERE workout = ?",
                            (workout,)).fetchall()
        return {r["exercise"]: (r["first"], r["second"]) for r in rows}
    finally:
        conn.close()


def save_targets(workout: str, targets: dict[str, tuple[int, int]]) -> None:
    conn = _connect()
    try:
        for exercise, (first, second) in targets.items():
            conn.execute("""
                INSERT INTO workout_targets (workout, exercise, first, second) VALUES (?, ?, ?, ?)
                ON CONFLICT(workout, exercise) DO UPDATE SET first = excluded.first, second = excluded.second
            """, (workout, exercise, first, second))
        conn.commit()
    finally:
        conn.close()
