"""Workout page: targets, set taps, fitness test ratings and the link to Today's exercise."""
import re
import sqlite3
from datetime import date, timedelta

import pytest

from app.auth import hash_password
from app.models import health, workouts
from app.services import today as today_svc
from app.services import workout as svc
from app.services.workout_figures import FIGURES

FETCH = {"X-Requested-With": "fetch"}


@pytest.fixture
def day():
    return today_svc.local_today().isoformat()


@pytest.fixture
def site(client, app_env):
    conn = sqlite3.connect(app_env)
    for table in ("workout_log", "workout_finished", "workout_targets", "health_records"):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
    yield client
    for table in ("workout_log", "workout_finished", "workout_targets", "health_records"):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
    conn.close()


def _login(client, db_path, role="admin"):
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT OR REPLACE INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                 (f"workout-{role}", hash_password("a long password"), role))
    conn.commit()
    conn.close()
    r = client.post("/login", data={"username": f"workout-{role}", "password": "a long password",
                                    "csrf_token": _token(client.get("/login"))})
    assert r.status_code == 303


def _token(page):
    return re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', page.text).group(1)


def _post(client, path, data, page="/workout/core", **kwargs):
    return client.post(path, data={**data, "csrf_token": _token(client.get(page))}, **kwargs)


def test_every_exercise_has_a_drawing_inside_its_box():
    for workout in svc.WORKOUTS.values():
        for ex in workout["exercises"]:
            assert ex["slug"] in FIGURES
    for frames in FIGURES.values():
        for f in frames:
            for line in (*f["lines"], *f["ghost"], *f["props"]):
                for point in line.split():
                    x, y = map(float, point.split(","))
                    assert 0 <= x <= 120 and 0 <= y <= 100


def test_rating_boundaries():
    assert [svc.rating(n, 20, 40) for n in (0, 19, 20, 39, 40, 99)] == [
        "poor", "poor", "good", "good", "excellent", "excellent"]


def test_entry_day_is_today_or_yesterday():
    today = date(2026, 12, 26)
    assert svc.entry_day("2026-12-26", today) == "2026-12-26"
    assert svc.entry_day("2026-12-25", today) == "2026-12-25"
    for bad in ("2026-12-24", "2026-12-27", "x"):
        with pytest.raises(ValueError):
            svc.entry_day(bad, today)


def test_needs_a_login_and_admin_to_write(site, app_env, day):
    assert site.get("/workout/core").headers["location"] == "/login"
    assert "/workout" not in site.get("/").text
    _login(site, app_env, "user")
    page = site.get("/workout/core")
    assert page.status_code == 200 and "Strict sit-up" in page.text and "finish workout" not in page.text
    site.cookies.set("csrf_token", "abc")
    for path in ("core/set", "core/finish", "core/targets", "test/results"):
        r = site.post(f"/workout/{path}", data={"csrf_token": "abc", "day": day, "exercise": "sit_up", "sets": "1"})
        assert r.status_code == 403, path
    assert workouts.get_log("core", day) == {}


def test_core_page_shows_the_agreed_exercises(site, app_env):
    _login(site, app_env)
    page = site.get("/workout/core").text
    shown = re.findall(r'<section class="workout-card" id="(\w+)">', page)
    assert shown == ["sit_up", "bird_dog", "windshield_wiper", "three_point", "kayaker", "push_up"]
    assert page.count("<svg class=\"workout-figure\"") == 6
    assert site.get("/workout/nope").status_code == 404
    assert site.get("/workout").headers["location"] == "/workout/core"


def test_tapping_sets(site, app_env, day):
    _login(site, app_env)
    data = {"day": day, "exercise": "sit_up"}
    assert _post(site, "/workout/core/set", {**data, "sets": "2"}, headers=FETCH).status_code == 204
    assert workouts.get_log("core", day) == {"sit_up": {"sets": 2, "amount": 15}}
    page = site.get("/workout/core").text
    assert page.count('aria-pressed="true"') == 2
    r = _post(site, "/workout/core/set", {**data, "sets": "0"})          # no script: a normal form post
    assert r.status_code == 303 and r.headers["location"] == "/workout/core#sit_up"
    assert workouts.get_log("core", day) == {}
    for bad in ({"sets": "11"}, {"sets": "-1"}, {"sets": "x"}, {"sets": "1", "exercise": "dip"},
                {"sets": "1", "day": "2020-01-01"}):
        assert _post(site, "/workout/core/set", {**data, **bad}).status_code == 400
    assert site.post("/workout/core/set", data={**data, "sets": "1", "csrf_token": "wrong"}).status_code == 400


def _exercise_checked(site):
    page = site.get("/today").text
    return re.findall(r'name="(\w+)" id="[\w-]+" value="([\d.]+)"\s+checked', page)


def test_finish_preselects_exercise_on_an_unlogged_day(site, app_env, day):
    _login(site, app_env)
    assert _post(site, "/workout/core/finish", {"day": day}).status_code == 400     # nothing done yet
    _post(site, "/workout/core/set", {"day": day, "exercise": "push_up", "sets": "1"})
    assert _exercise_checked(site) == []
    assert _post(site, "/workout/core/finish", {"day": day}).status_code == 303
    assert "Workout finished" in site.get("/workout/core").text
    assert health.get_record(day) is None               # no false zero for drinks and TV
    assert _exercise_checked(site) == [("exercise_hours", "0.5")]


@pytest.mark.parametrize("before, after", [(0.0, 0.5), (0.25, 0.5), (1.5, 1.5)])
def test_finish_raises_but_never_lowers_a_logged_day(site, app_env, day, before, after):
    _login(site, app_env)
    health.upsert_core(day, before, 2, 1.0)
    _post(site, "/workout/core/set", {"day": day, "exercise": "push_up", "sets": "1"})
    _post(site, "/workout/core/finish", {"day": day})
    rec = health.get_record(day)
    assert (rec["exercise_hours"], rec["drinks"], rec["tv_hours"]) == (after, 2, 1.0)


def test_fitness_test_results_ratings_and_history(site, app_env, day):
    _login(site, app_env)
    earlier = (date.fromisoformat(day) - timedelta(days=30)).isoformat()
    workouts.save_entries("test", earlier, {"push_up": (1, 18)})
    form = {"day": day, "result_push_up": "41", "result_pull_up": "5", "result_dip": "0", "result_sit_up": ""}
    assert _post(site, "/workout/test/results", form, "/workout/test").status_code == 303
    log = workouts.get_log("test", day)
    assert {k: v["amount"] for k, v in log.items()} == {"push_up": 41, "pull_up": 5, "dip": 0}
    page = site.get("/workout/test").text
    assert "41 reps: <strong>excellent</strong>" in page
    assert "5 reps: <strong>good</strong>" in page
    assert "0 reps: <strong>poor</strong>" in page
    assert "last time 18" in page and svc.day_label(earlier) in page
    assert workouts.finished_on(day) == {"test"}

    assert _post(site, "/workout/test/results", {**form, "result_dip": "4.5"}, "/workout/test").status_code == 400
    assert _post(site, "/workout/test/results", {"day": day}, "/workout/test").status_code == 303   # all cleared
    assert workouts.get_log("test", day) == {} and workouts.finished_on(day) == set()


def test_editing_targets(site, app_env, day):
    _login(site, app_env)
    form = {}
    for ex in svc.WORKOUTS["core"]["exercises"]:
        form[f"first_{ex['slug']}"], form[f"second_{ex['slug']}"] = map(str, ex["default"])
    form.update(first_bridge="2", second_bridge="45", first_kayaker="0")
    assert _post(site, "/workout/core/targets", form).status_code == 303
    page = site.get("/workout/core").text
    assert "2 &times; 45 seconds" in page and 'data-start="45"' in page
    assert 'id="kayaker"' not in page
    assert _post(site, "/workout/core/targets", {**form, "second_bridge": "0"}).status_code == 400

    test_form = {f"{f}_{ex['slug']}": str(v) for ex in svc.WORKOUTS["test"]["exercises"]
                 for f, v in zip(("first", "second"), ex["default"])}
    bad = {**test_form, "first_dip": "20", "second_dip": "20"}
    assert _post(site, "/workout/test/targets", bad, "/workout/test").status_code == 400
