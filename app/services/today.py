"""Logic behind the Today page: the day in the user's timezone, the tap-button
presets for the health form, input validation, and the budget arithmetic."""
from __future__ import annotations

import calendar
import math
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# (stored value, button label). The last option in each list means "this or more".
EXERCISE_OPTIONS = [(0.0, "none"), (0.5, "30m"), (1.0, "1h"), (1.5, "1.5h+")]
DRINK_OPTIONS = [(0, "0"), (1, "1"), (2, "2"), (3, "3"), (4, "4+")]
TV_OPTIONS = [(0.0, "none"), (1.0, "1h"), (2.0, "2h"), (3.0, "3h+")]

MAX_AMOUNT = 1_000_000
TRACKER_DAYS = 7
TREND_WEEKS = 8
TREND_MONTHS = 6


def local_today() -> date:
    """Today in APP_TIMEZONE (an IANA name such as America/Los_Angeles).

    Without it the server's own clock is used, which in the Docker image is UTC
    and so rolls over to tomorrow during a US evening.
    """
    name = os.environ.get("APP_TIMEZONE", "").strip()
    if name:
        try:
            return datetime.now(ZoneInfo(name)).date()
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return date.today()


def parse_iso_date(raw: str) -> date:
    try:
        return date.fromisoformat(raw.strip())
    except (AttributeError, ValueError):
        raise ValueError("Invalid date")


def selected_day(raw: str | None, today: date) -> date:
    """The day the page is showing: `raw` if it is one of the tracker days, else today."""
    if raw:
        try:
            day = parse_iso_date(raw)
        except ValueError:
            return today
        if today - timedelta(days=TRACKER_DAYS - 1) <= day <= today:
            return day
    return today


def snap(value: float, options: list[tuple]) -> float:
    """The preset closest to a stored value, so older free-typed records pre-select a button."""
    return min((v for v, _ in options), key=lambda v: (abs(v - value), -v))


def _preset(raw: str, options: list[tuple], name: str):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid {name}")
    for v, _ in options:
        if v == value:
            return v
    raise ValueError(f"Invalid {name}")


def validate_health(record_date: str, exercise: str, drinks: str, tv: str,
                    today: date) -> tuple[str, float, int, float]:
    day = parse_iso_date(record_date)
    if day > today:
        raise ValueError("Date is in the future")
    return (
        day.isoformat(),
        _preset(exercise, EXERCISE_OPTIONS, "exercise"),
        int(_preset(drinks, DRINK_OPTIONS, "drinks")),
        _preset(tv, TV_OPTIONS, "TV"),
    )


def validate_amount(amount: float, allow_zero: bool = False) -> float:
    if not math.isfinite(amount) or amount < 0 or amount > MAX_AMOUNT:
        raise ValueError("Invalid amount")
    if amount == 0 and not allow_zero:
        raise ValueError("Invalid amount")
    return round(amount, 2)


def validate_expense(txn_date: str, amount: float, category: str,
                     active_categories: list[dict]) -> tuple[str, float, str]:
    day = parse_iso_date(txn_date)
    if category not in {c["name"] for c in active_categories}:
        raise ValueError("Invalid category")
    return day.isoformat(), validate_amount(amount), category


def month_bounds(today: date) -> tuple[date, date]:
    """First day of this month and first day of the next."""
    start = today.replace(day=1)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def budget_status(today: date, budget: float | None, spent: float) -> dict:
    """What the budget readout shows. `per_day` spreads what is left over the
    days remaining in the month, counting today."""
    days_left = calendar.monthrange(today.year, today.month)[1] - today.day + 1
    status = {"budget": budget, "spent": spent, "days_left": days_left}
    if not budget:
        return status
    left = budget - spent
    status.update({
        "left": left,
        "over": left < 0,
        "pct": max(0, min(100, round(spent / budget * 100))),
        "per_day": max(left, 0) / days_left,
    })
    return status


def _hours(value: float) -> str:
    if value == 0:
        return "none"
    if value < 1:
        return f"{round(value * 60)}m"
    return f"{value:g}h"


def week_rows(today: date, records: list[dict], selected: date) -> list[dict]:
    """The last seven days, newest first, with the three tracked values for each."""
    by_date = {r["date"]: r for r in records}
    rows = []
    for i in range(TRACKER_DAYS):
        d = today - timedelta(days=i)
        rec = by_date.get(d.isoformat())
        rows.append({
            "date": d.isoformat(),
            "label": "Today" if d == today else f"{d.strftime('%a')} {d.day}",
            "logged": rec is not None,
            "selected": d == selected,
            "exercise": _hours(rec["exercise_hours"]) if rec else "",
            "drinks": str(rec["drinks"]) if rec else "",
            "tv": _hours(rec["tv_hours"]) if rec else "",
        })
    return rows


def week_start(day: date) -> date:
    """The Monday of the week `day` falls in (weeks run Monday to Sunday)."""
    return day - timedelta(days=day.weekday())


def trend_start(today: date) -> date:
    """The Monday that opens the oldest week in the trends table."""
    return week_start(today) - timedelta(weeks=TREND_WEEKS - 1)


def _total_hours(value: float) -> str:
    return "0" if value == 0 else f"{value:g}h"


def _direction(now: float, before: float) -> str:
    if now > before:
        return "up"
    if now < before:
        return "down"
    return ""


def weekly_trends(today: date, records: list[dict], spend_by_day: list[dict]) -> list[dict]:
    """The last TREND_WEEKS weeks, newest first: totals for the three tracked
    measures, how many days were logged, and discretionary spend.

    Totals, not averages: an unlogged day is shown as missing ("5/7"), never
    counted as a zero. Each finished week also says whether a total went up or
    down against the week before, but only when both weeks are fully logged,
    so a gap in the log is not read as an improvement. The current week gets
    no direction because it is not over yet.
    """
    first = trend_start(today)
    weeks = [
        {"start": first + timedelta(weeks=i), "exercise": 0.0, "drinks": 0, "tv": 0.0,
         "logged": 0, "spend": 0.0}
        for i in range(TREND_WEEKS)
    ]

    def bucket(iso: str) -> dict | None:
        index = (date.fromisoformat(iso) - first).days // 7
        return weeks[index] if 0 <= index < TREND_WEEKS else None

    for rec in records:
        week = bucket(rec["date"])
        if week is not None:
            week["exercise"] += rec["exercise_hours"] or 0
            week["drinks"] += rec["drinks"] or 0
            week["tv"] += rec["tv_hours"] or 0
            week["logged"] += 1
    for row in spend_by_day:
        week = bucket(row["date"])
        if week is not None:
            week["spend"] += row["total"]

    rows = []
    for i, week in enumerate(weeks):
        current = i == TREND_WEEKS - 1
        days = today.weekday() + 1 if current else 7
        before = weeks[i - 1] if i else None
        comparable = (not current and before is not None
                      and week["logged"] == 7 and before["logged"] == 7)
        start = week["start"]
        rows.append({
            "label": "This week" if current else f"{start.day} {start.strftime('%b')}",
            "current": current,
            "has_log": week["logged"] > 0,
            "logged": f"{week['logged']}/{days}",
            "exercise": _total_hours(week["exercise"]),
            "drinks": str(week["drinks"]),
            "tv": _total_hours(week["tv"]),
            "spend": week["spend"],
            "exercise_dir": _direction(week["exercise"], before["exercise"]) if comparable else "",
            "drinks_dir": _direction(week["drinks"], before["drinks"]) if comparable else "",
            "tv_dir": _direction(week["tv"], before["tv"]) if comparable else "",
            "spend_dir": _direction(week["spend"], before["spend"]) if before and not current else "",
        })
    rows.reverse()
    return rows


def month_history(today: date, budget: float | None, spend_between) -> list[dict]:
    """Discretionary spend for the last TREND_MONTHS months, newest first.

    `spend_between(start, end)` returns the spend for start <= date < end.
    Only the current budget is stored, so every month is measured against it.
    """
    rows = []
    start, end = month_bounds(today)
    for i in range(TREND_MONTHS):
        spent = spend_between(start.isoformat(), end.isoformat())
        row = {"label": start.strftime("%b %Y"), "current": i == 0, "spent": spent, "diff": None}
        if budget:
            row["diff"] = budget - spent      # positive: under budget
        rows.append(row)
        end = start
        start = (start - timedelta(days=1)).replace(day=1)
    return rows


def health_choices(record: dict | None) -> list[dict]:
    """The three button groups, each with the option to pre-select (None when the day is unlogged)."""
    groups = [
        ("exercise_hours", "Exercise", EXERCISE_OPTIONS),
        ("drinks", "Drinks", DRINK_OPTIONS),
        ("tv_hours", "TV", TV_OPTIONS),
    ]
    return [
        {
            "name": name,
            "label": label,
            "options": [{"value": v, "label": text} for v, text in options],
            "current": snap(record[name], options) if record else None,
        }
        for name, label, options in groups
    ]
