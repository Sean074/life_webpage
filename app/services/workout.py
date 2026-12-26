"""The workout page: which exercises each workout holds, targets, ratings and history.

Two kinds of workout. "sets": tick off sets of a target number of reps or seconds.
"test": do as many reps as possible in 60 seconds and rate the result. To add a
workout, add it to WORKOUTS; to add an exercise, add its drawing to workout_figures.py.
"""
from __future__ import annotations

from datetime import date, timedelta

from app.services.today import parse_iso_date
from app.services.workout_figures import FIGURES

REST_SECONDS = 30
TEST_SECONDS = 60
MAX_SETS = 10
MAX_AMOUNT = 600
HISTORY_DAYS = 8
# What a finished workout counts for on the Today page: its smallest exercise button.
EXERCISE_HOURS = 0.5


def _ex(slug: str, name: str, unit: str, cue: str, first: int, second: int) -> dict:
    return {"slug": slug, "name": name, "unit": unit, "cue": cue, "default": (first, second)}


# "sets" exercises: default = (sets, reps or seconds). 0 sets keeps an exercise in the list but off the page.
# "test" exercises: default = (good, excellent). These are rough starting points, not a published standard.
WORKOUTS: dict[str, dict] = {
    "core": {"name": "General core", "kind": "sets", "exercises": [
        _ex("sit_up", "Strict sit-up", "reps",
            "Feet hooked, arms crossed on your chest. Rise from the hips with a straight back until elbows meet thighs.", 3, 15),
        _ex("bird_dog", "Bird dog", "reps each side",
            "On all fours, one arm straight ahead. Draw a big oval in the air with the opposite knee, keeping hips level.", 3, 10),
        _ex("windshield_wiper", "Windshield wiper", "reps",
            "On your back, arms wide, legs straight up. Lower both feet to one side, back up, then the other: one rep. Bend your knees to make it easier.", 3, 10),
        _ex("three_point", "Three point / two point", "seconds",
            "Push-up position. Lift one limb at a time and hold without twisting. Too easy? Lift the opposite hand and foot together.", 3, 30),
        _ex("kayaker", "Kayaker", "reps",
            "Sit with knees bent and feet off the floor. Turn your shoulders to touch your hands to the floor beside each hip.", 3, 20),
        _ex("push_up", "Push-up", "reps",
            "One straight line from head to heels. Lower your chest to the floor and push back up.", 3, 15),
        _ex("super_push_up", "Super push-up", "reps",
            "Start with hips high. Sweep nose, chin and chest low between your hands, finish with chest up, then reverse it.", 0, 8),
        _ex("hanging_leg_raise", "Hanging leg raise", "reps",
            "Hang from a bar and raise straight legs towards it without swinging. Bend your knees to make it easier.", 0, 8),
        _ex("bridge", "Bridge", "seconds",
            "Belly up on hands and feet, knees square, hips pushed high. Harder: straighten one leg in line with your body.", 0, 30),
        _ex("l_sit", "L-sit", "seconds",
            "Sit with legs straight and hands by your hips. Press down to lift your hips, then your feet.", 0, 10),
        _ex("side_plank", "Side plank", "reps each side",
            "Straight body on one hand, other arm to the ceiling. Bring it down to touch the floor and back up.", 0, 5),
    ]},
    "test": {"name": "Fitness test", "kind": "test", "exercises": [
        _ex("dip", "Dips", "reps", "Lower until your elbows reach 90 degrees, then press to straight arms.", 8, 20),
        _ex("sit_up", "Sit-ups", "reps", "Back flat to elbows on thighs. Keep it controlled.", 25, 40),
        _ex("pull_up", "Pull-ups", "reps", "Straight arms at the bottom, chin over the bar at the top.", 5, 12),
        _ex("push_up", "Push-ups", "reps", "Chest to the floor, body straight, arms straight at the top.", 20, 40),
        _ex("burpee", "Burpees", "reps", "Hands down, kick back to a push-up position, jump in, jump up.", 12, 20),
    ]},
}


def get_workout(key: str) -> dict:
    if key not in WORKOUTS:
        raise ValueError("Unknown workout")
    return WORKOUTS[key]


def entry_day(raw: str, today: date) -> str:
    """The day an entry is for: today, or yesterday for a page left open past midnight."""
    day = parse_iso_date(raw)
    if day not in (today, today - timedelta(days=1)):
        raise ValueError("Date is out of range")
    return day.isoformat()


def _whole(raw, low: int, high: int, what: str) -> int:
    try:
        value = int(str(raw).strip())
    except ValueError:
        raise ValueError(f"{what} must be a whole number")
    if not low <= value <= high:
        raise ValueError(f"{what} must be from {low} to {high}")
    return value


def rating(amount: int, good: int, excellent: int) -> str:
    if amount >= excellent:
        return "excellent"
    return "good" if amount >= good else "poor"


def exercises(key: str, saved: dict[str, tuple[int, int]]) -> list[dict]:
    """The workout's exercises with the targets in force and their drawings."""
    return [{**ex, "figure": FIGURES[ex["slug"]], "target": saved.get(ex["slug"], ex["default"])}
            for ex in get_workout(key)["exercises"]]


def set_cards(items: list[dict], log: dict[str, dict]) -> list[dict]:
    """Exercises to show on a sets workout. One switched off stays visible on a day it was done."""
    cards = []
    for ex in items:
        done = log.get(ex["slug"], {}).get("sets", 0)
        sets, amount = ex["target"]
        if sets or done:
            cards.append({**ex, "sets": sets, "amount": amount, "done": done, "buttons": max(sets, done)})
    return cards


def test_cards(items: list[dict], log: dict[str, dict], previous: dict[str, int]) -> list[dict]:
    cards = []
    for ex in items:
        good, excellent = ex["target"]
        result = log.get(ex["slug"], {}).get("amount")
        cards.append({**ex, "good": good, "excellent": excellent, "result": result,
                      "rating": None if result is None else rating(result, good, excellent),
                      "previous": previous.get(ex["slug"])})
    return cards


def validate_set(key: str, slug: str, sets, items: list[dict]) -> tuple[int, int] | None:
    """(sets, target amount) to store for a tap, or None when the tap clears the exercise."""
    if get_workout(key)["kind"] != "sets":
        raise ValueError("Not a sets workout")
    target = next((ex["target"] for ex in items if ex["slug"] == slug), None)
    if target is None:
        raise ValueError("Unknown exercise")
    count = _whole(sets, 0, MAX_SETS, "Sets")
    return (count, target[1]) if count else None


def validate_results(form, items: list[dict]) -> dict[str, tuple[int, int] | None]:
    """Fitness test results from the form. A blank box means not done."""
    entries: dict[str, tuple[int, int] | None] = {}
    for ex in items:
        raw = str(form.get(f"result_{ex['slug']}", "")).strip()
        entries[ex["slug"]] = (1, _whole(raw, 0, MAX_AMOUNT, ex["name"])) if raw else None
    return entries


def validate_targets(key: str, form) -> dict[str, tuple[int, int]]:
    kind = get_workout(key)["kind"]
    targets = {}
    for ex in get_workout(key)["exercises"]:
        first, second = form.get(f"first_{ex['slug']}", ""), form.get(f"second_{ex['slug']}", "")
        if kind == "sets":
            targets[ex["slug"]] = (_whole(first, 0, MAX_SETS, f"{ex['name']} sets"),
                                   _whole(second, 1, MAX_AMOUNT, f"{ex['name']} target"))
        else:
            good = _whole(first, 1, MAX_AMOUNT, f"{ex['name']} good")
            excellent = _whole(second, 1, MAX_AMOUNT, f"{ex['name']} excellent")
            if excellent <= good:
                raise ValueError(f"{ex['name']}: excellent must be higher than good")
            targets[ex["slug"]] = (good, excellent)
    return targets


def _by_day(rows: list[dict]) -> dict[str, dict[str, dict]]:
    days: dict[str, dict[str, dict]] = {}
    for r in rows:
        days.setdefault(r["date"], {})[r["exercise"]] = r
    return days


def previous_results(rows: list[dict], today: str) -> dict[str, int]:
    """The latest result before today for each exercise. `rows` are newest first."""
    latest: dict[str, int] = {}
    for r in rows:
        if r["date"] < today:
            latest.setdefault(r["exercise"], r["amount"])
    return latest


def day_label(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b %Y')}"


def sets_history(rows: list[dict]) -> list[dict]:
    return [{"label": day_label(day), "exercises": len(done), "sets": sum(r["sets"] for r in done.values())}
            for day, done in _by_day(rows).items()]


def test_history(rows: list[dict], items: list[dict]) -> list[dict]:
    """One row per test day, each result rated against the targets now in force."""
    history = []
    for day, done in _by_day(rows).items():
        cells = []
        for ex in items:
            row = done.get(ex["slug"])
            cells.append({"amount": row["amount"], "rating": rating(row["amount"], *ex["target"])} if row else None)
        history.append({"label": day_label(day), "cells": cells})
    return history
