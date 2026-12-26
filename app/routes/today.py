import secrets
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import CSRF_COOKIE_NAME, _CSRF_COOKIE_KWARGS, require_admin, require_auth, verify_csrf
from app.models import expenses as expenses_model
from app.models import health as health_model
from app.models import todos as todos_model
from app.models import workouts as workouts_model
from app.services import today as today_service
from app.services import workout as workout_service
from app.templates_config import templates

router = APIRouter(prefix="/today")


def _back(day: str) -> RedirectResponse:
    """Return to the page, staying on the day just edited when it is not today."""
    today = today_service.local_today()
    shown = today_service.selected_day(day, today)
    url = "/today" if shown == today else f"/today?date={shown.isoformat()}"
    return RedirectResponse(url, status_code=303)


@router.get("", response_class=HTMLResponse)
async def today_index(request: Request, date: Optional[str] = None,
                      user: dict = Depends(require_auth)):
    today = today_service.local_today()
    day = today_service.selected_day(date, today)
    month_start, month_end = today_service.month_bounds(today)
    week_start = today - timedelta(days=today_service.TRACKER_DAYS - 1)

    spent = expenses_model.get_discretionary_total(month_start.isoformat(), month_end.isoformat())
    records = health_model.get_records_between(week_start.isoformat(), today.isoformat())
    budget = expenses_model.get_monthly_budget()
    trend_start = today_service.trend_start(today).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()
    week_todos = todos_model.get_todos_between(week_start.isoformat(), today.isoformat())
    day_todos = [t for t in week_todos if t["date"] == day.isoformat()]

    token = secrets.token_hex(16)
    resp = templates.TemplateResponse(request, "today/index.html", {
        "user": user,
        "active": "today",
        "csrf_token": token,
        "day": day.isoformat(),
        "day_label": "today" if day == today else f"{day.strftime('%a')} {day.day} {day.strftime('%b')}",
        "is_today": day == today,
        "month_label": today.strftime("%B %Y"),
        "budget": today_service.budget_status(today, budget, spent),
        "today_total": expenses_model.get_today_total(today.isoformat()),
        "month_total": expenses_model.get_month_total(today.year, today.month),
        "categories": expenses_model.get_categories(active_only=True),
        "day_transactions": expenses_model.get_transactions_on(day.isoformat()),
        "health_choices": today_service.health_choices(
            health_model.get_record(day.isoformat()),
            workout_service.EXERCISE_HOURS if workouts_model.finished_on(day.isoformat()) else None),
        "day_todos": day_todos,
        "day_plan": today_service.plan_fields(day_todos),
        "tomorrow": tomorrow,
        "tomorrow_plan": today_service.plan_fields(todos_model.get_todos(tomorrow)),
        "todo_score": today_service.todo_score(week_todos),
        "todo_max_len": today_service.TODO_MAX_LEN,
        "week_rows": today_service.week_rows(today, records, day, week_todos),
        "trend_rows": today_service.weekly_trends(
            today,
            health_model.get_records_between(trend_start, today.isoformat()),
            expenses_model.get_discretionary_by_day(trend_start, tomorrow)),
        "month_rows": today_service.month_history(
            today, budget, expenses_model.get_discretionary_total),
    })
    resp.set_cookie(CSRF_COOKIE_NAME, token, **_CSRF_COOKIE_KWARGS)
    return resp


@router.post("/expense")
async def add_expense(
    request: Request,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    txn_date: str = Form(...),
    amount: float = Form(...),
    category: str = Form(...),
):
    try:
        day, amount, category = today_service.validate_expense(
            txn_date, amount, category, expenses_model.get_categories(active_only=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    expenses_model.add_transaction(day, amount, "", category, "", "debit")
    return _back(day)


@router.post("/expense/{txn_id}/delete")
async def delete_expense(
    request: Request,
    txn_id: int,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    day: str = Form(""),
):
    expenses_model.delete_transaction(txn_id)
    return _back(day)


@router.post("/health")
async def log_health(
    request: Request,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    record_date: str = Form(...),
    exercise_hours: str = Form(...),
    drinks: str = Form(...),
    tv_hours: str = Form(...),
):
    try:
        day, exercise, drink_count, tv = today_service.validate_health(
            record_date, exercise_hours, drinks, tv_hours, today_service.local_today())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    health_model.upsert_core(day, exercise, drink_count, tv)
    return _back(day)


@router.post("/todos")
async def save_todos(
    request: Request,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    plan_date: str = Form(...),
    item1: str = Form(""),
    item2: str = Form(""),
    item3: str = Form(""),
    day: str = Form(""),
):
    try:
        plan_day, texts = today_service.validate_plan(
            plan_date, [item1, item2, item3], today_service.local_today())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    todos_model.save_plan(plan_day, texts)
    return _back(day)


@router.post("/todos/mark")
async def mark_todo(
    request: Request,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    todo_date: str = Form(...),
    position: str = Form(...),
    state: str = Form(...),
):
    try:
        day, pos, done = today_service.validate_mark(
            todo_date, position, state, today_service.local_today())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    todos_model.set_done(day, pos, done)
    return _back(day)


@router.post("/budget")
async def set_budget(
    request: Request,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    amount: float = Form(...),
):
    try:
        amount = today_service.validate_amount(amount, allow_zero=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    expenses_model.set_monthly_budget(amount or None)
    return RedirectResponse("/today", status_code=303)
