from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent.parent / "data" / "app.db"


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_todos_between(start: str, end: str) -> list[dict]:
    """To-do items for start <= date <= end (ISO dates), in list order."""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT date, position, text, done FROM todos "
            "WHERE date >= ? AND date <= ? ORDER BY date, position",
            (start, end),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_todos(date: str) -> list[dict]:
    return get_todos_between(date, date)


def save_plan(date: str, texts: list[str]) -> None:
    """Store the day's list: `texts[0]` is position 1. A blank text removes that item.

    An item whose text is unchanged keeps its done / not done mark; a reworded
    item goes back to unmarked.
    """
    conn = _connect()
    try:
        for position, text in enumerate(texts, start=1):
            if not text:
                conn.execute("DELETE FROM todos WHERE date = ? AND position = ?", (date, position))
                continue
            conn.execute("""
                INSERT INTO todos (date, position, text) VALUES (?, ?, ?)
                ON CONFLICT(date, position) DO UPDATE SET
                    done = CASE WHEN todos.text = excluded.text THEN todos.done ELSE NULL END,
                    text = excluded.text
            """, (date, position, text))
        conn.commit()
    finally:
        conn.close()


def set_done(date: str, position: int, done: int | None) -> None:
    """Mark an item done (1), not done (0) or unmarked (None)."""
    conn = _connect()
    try:
        conn.execute("UPDATE todos SET done = ? WHERE date = ? AND position = ?", (done, date, position))
        conn.commit()
    finally:
        conn.close()
