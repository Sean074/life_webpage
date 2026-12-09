import secrets
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import CSRF_COOKIE_NAME, _CSRF_COOKIE_KWARGS, require_admin, require_auth, verify_csrf
from app.models import wealth as wealth_model
from app.services import wealth as wealth_svc
from app.services import today as today_service
from app.templates_config import templates

router = APIRouter(prefix="/wealth")

ACCOUNT_TYPES = ["savings", "investment", "retirement", "property", "liability"]


def _record_snapshot() -> None:
    """After any change to the accounts, store the resulting net worth against its as-of date."""
    accounts = wealth_model.get_accounts()
    if accounts:
        as_of = wealth_svc.as_of_date(accounts, today_service.local_today())
        wealth_model.record_snapshot(as_of.isoformat(), wealth_svc.current_net_worth(accounts))


@router.get("", response_class=HTMLResponse)
async def wealth_index(request: Request, dollars: Optional[str] = None,
                       user: dict = Depends(require_auth)):
    today = today_service.local_today()
    todays_dollars = dollars == "today"     # anything else is the default, future dollars
    accounts = wealth_model.get_accounts()
    params = wealth_model.get_projection_params()
    net_worth = wealth_svc.current_net_worth(accounts)
    as_of = wealth_svc.as_of_date(accounts, today)
    history = wealth_svc.merged_history(
        wealth_svc.load_history(), wealth_model.get_snapshots(), as_of, net_worth, bool(accounts))
    blend = wealth_svc.blended_return(accounts, params)
    model = wealth_svc.model_params(params, accounts)
    projection = wealth_svc.run_projection(model, net_worth, as_of)
    backward_projection = wealth_svc.run_backward_projection(model, net_worth, as_of)
    token = secrets.token_hex(16)
    resp = templates.TemplateResponse(request, "wealth/index.html", {
        "user": user,
        "active": "wealth",
        "accounts": accounts,
        "params": params,
        "history": history,
        "net_worth": net_worth,
        "as_of": as_of.isoformat(),
        "as_of_label": f"{as_of.day} {as_of.strftime('%b %Y')}",
        "projection": projection,
        "todays_dollars": todays_dollars,
        "chart": wealth_svc.chart_series(
            history, backward_projection, projection, as_of, net_worth,
            inflation=float(params["inflation_rate"]) if todays_dollars else None),
        "account_types": ACCOUNT_TYPES,
        "blend": blend,
        "csrf_token": token,
        "today": today.isoformat(),
    })
    resp.set_cookie(CSRF_COOKIE_NAME, token, **_CSRF_COOKIE_KWARGS)
    return resp


@router.post("/accounts/bulk-update")
async def bulk_update_accounts(
    request: Request,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    last_updated: str = Form(None),
):
    if last_updated is None:
        last_updated = today_service.local_today().isoformat()
    form = await request.form()
    accounts = wealth_model.get_accounts()
    for acct in accounts:
        raw = form.get(f"balance_{acct['id']}")
        if raw is not None:
            try:
                wealth_model.upsert_account(
                    acct["name"], float(raw), acct["type"],
                    acct["institution"], last_updated, account_id=acct["id"],
                )
            except ValueError:
                pass
    _record_snapshot()
    return RedirectResponse("/wealth", status_code=303)


@router.post("/accounts")
async def add_account(
    request: Request,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    name: str = Form(...),
    balance: float = Form(...),
    type_: str = Form(..., alias="type"),
    institution: str = Form(""),
    last_updated: str = Form(...),
):
    wealth_model.upsert_account(name, balance, type_, institution, last_updated)
    _record_snapshot()
    return RedirectResponse("/wealth", status_code=303)


@router.post("/accounts/{account_id}/edit")
async def edit_account(
    request: Request,
    account_id: int,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    name: str = Form(...),
    balance: float = Form(...),
    type_: str = Form(..., alias="type"),
    institution: str = Form(""),
    last_updated: str = Form(...),
):
    wealth_model.upsert_account(name, balance, type_, institution, last_updated, account_id=account_id)
    _record_snapshot()
    return RedirectResponse("/wealth", status_code=303)


@router.post("/accounts/{account_id}/delete")
async def delete_account(
    request: Request,
    account_id: int,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
):
    wealth_model.delete_account(account_id)
    _record_snapshot()
    return RedirectResponse("/wealth", status_code=303)


@router.post("/projection")
async def update_projection(
    request: Request,
    user: dict = Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    csrf_token: str = Form(...),
    annual_salary: float = Form(...),
    annual_spending: float = Form(...),
    salary_growth_rate: float = Form(...),
    inflation_rate: float = Form(...),
    investment_return_rate: float = Form(...),
    retirement_year: int = Form(...),
    retirement_spending_adj: float = Form(...),
    horizon_year: int = Form(...),
    cash_return_rate: float = Form(...),
    retirement_income: float = Form(...),
    retirement_tax_rate: float = Form(...),
    retirement_income_start_year: int = Form(0),
):
    try:
        params = wealth_svc.validate_params({
            "annual_salary": annual_salary,
            "annual_spending": annual_spending,
            "salary_growth_rate": salary_growth_rate,
            "inflation_rate": inflation_rate,
            "investment_return_rate": investment_return_rate,
            "retirement_year": retirement_year,
            "retirement_spending_adj": retirement_spending_adj,
            "horizon_year": horizon_year,
            "cash_return_rate": cash_return_rate,
            "retirement_income": retirement_income,
            "retirement_tax_rate": retirement_tax_rate,
            "retirement_income_start_year": retirement_income_start_year,
        })
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    wealth_model.update_projection_params(params)
    return RedirectResponse("/wealth", status_code=303)
