import secrets

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.auth import CSRF_COOKIE_NAME, _CSRF_COOKIE_KWARGS, require_admin, require_auth, verify_csrf
from app.models import health as health_model
from app.models import workouts as model
from app.services import today as today_service
from app.services import workout as svc
from app.templates_config import templates

router = APIRouter(prefix="/workout")


def _checked(fn, *args):
    try:
        return fn(*args)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _workout(key: str) -> dict:
    try:
        return svc.get_workout(key)
    except ValueError:
        raise HTTPException(status_code=404)


def _finish(key: str, day: str) -> None:
    """Mark the workout finished and carry it to the day's exercise. A day with no health
    record yet is not given one (it would read as zero drinks and TV); Today pre-selects
    the exercise button instead."""
    model.set_finished(key, day, True)
    health_model.raise_exercise(day, svc.EXERCISE_HOURS)


@router.get("")
async def workout_index(user: dict = Depends(require_auth)):
    return RedirectResponse("/workout/core", status_code=303)


@router.get("/{key}", response_class=HTMLResponse)
async def workout_page(request: Request, key: str, user: dict = Depends(require_auth)):
    workout = _workout(key)
    today = today_service.local_today().isoformat()
    items = svc.exercises(key, model.get_targets(key))
    log = model.get_log(key, today)
    rows = model.get_recent_log(key, svc.HISTORY_DAYS)
    is_test = workout["kind"] == "test"

    token = secrets.token_hex(16)
    resp = templates.TemplateResponse(request, f"workout/{workout['kind']}.html", {
        "user": user,
        "active": "workout",
        "csrf_token": token,
        "key": key,
        "workout": workout,
        "workouts": svc.WORKOUTS,
        "day": today,
        "day_label": svc.day_label(today),
        "items": items,
        "cards": (svc.test_cards(items, log, svc.previous_results(rows, today)) if is_test
                  else svc.set_cards(items, log)),
        "history": svc.test_history(rows, items) if is_test else svc.sets_history(rows),
        "finished": key in model.finished_on(today),
        "any_done": bool(log),
        "rest_seconds": svc.REST_SECONDS,
        "test_seconds": svc.TEST_SECONDS,
        "max_sets": svc.MAX_SETS,
        "max_amount": svc.MAX_AMOUNT,
    })
    resp.set_cookie(CSRF_COOKIE_NAME, token, **_CSRF_COOKIE_KWARGS)
    return resp


@router.post("/{key}/set")
async def save_set(
    request: Request,
    key: str,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    day: str = Form(...),
    exercise: str = Form(...),
    sets: str = Form(...),
):
    _workout(key)
    date = _checked(svc.entry_day, day, today_service.local_today())
    entry = _checked(svc.validate_set, key, exercise, sets, svc.exercises(key, model.get_targets(key)))
    model.save_entries(key, date, {exercise: entry})
    if request.headers.get("X-Requested-With") == "fetch":
        return Response(status_code=204)      # workout.js updates the buttons in place
    return RedirectResponse(f"/workout/{key}#{exercise}", status_code=303)


@router.post("/{key}/finish")
async def finish(
    key: str,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    day: str = Form(...),
):
    _workout(key)
    date = _checked(svc.entry_day, day, today_service.local_today())
    if not model.get_log(key, date):
        raise HTTPException(status_code=400, detail="Nothing logged yet")
    _finish(key, date)
    return RedirectResponse(f"/workout/{key}#finish", status_code=303)


@router.post("/{key}/results")
async def save_results(
    request: Request,
    key: str,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    day: str = Form(...),
):
    if _workout(key)["kind"] != "test":
        raise HTTPException(status_code=404)
    date = _checked(svc.entry_day, day, today_service.local_today())
    entries = _checked(svc.validate_results, await request.form(), svc.exercises(key, model.get_targets(key)))
    model.save_entries(key, date, entries)
    if any(entries.values()):
        _finish(key, date)
    else:
        model.set_finished(key, date, False)
    return RedirectResponse(f"/workout/{key}", status_code=303)


@router.post("/{key}/targets")
async def save_targets(
    request: Request,
    key: str,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
):
    _workout(key)
    model.save_targets(key, _checked(svc.validate_targets, key, await request.form()))
    return RedirectResponse(f"/workout/{key}", status_code=303)
