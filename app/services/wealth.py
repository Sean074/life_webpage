from __future__ import annotations

import csv
import math
import re
from datetime import date, datetime
from pathlib import Path

FINANCE_CSV = Path(__file__).parent.parent.parent / "data" / "finance.csv"

_ACCOUNT_TYPES = {
    "acorn": "investment",
    "boa": "savings",
    "becu": "savings",
    "wise": "savings",
    "oz": "property",
    "etrade": "investment",
    "401k": "retirement",
    "super": "retirement",
    "debt": "liability",
}


def _parse_amount(val: str) -> float:
    val = val.strip().replace(",", "").replace("$", "").replace(" ", "")
    if not val:
        return 0.0
    try:
        return float(val)
    except ValueError:
        return 0.0


def _parse_date(raw: str) -> str | None:
    raw = raw.strip()
    # Try common formats
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%-m/%-d/%Y", "%-m/%-d/%y",
                "%d %B %Y", "%d %b %Y", "%d %B %y", "%d %b %y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    # e.g. "3/17/22" — ambiguous two-digit year
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2})", raw)
    if m:
        mo, dy, yr = m.groups()
        year = 2000 + int(yr)
        return date(year, int(mo), int(dy)).isoformat()
    return None


def _account_type(name: str) -> str:
    key = name.lower().split("(")[0].strip()
    for k, v in _ACCOUNT_TYPES.items():
        if k in key:
            return v
    return "savings"


def load_history() -> list[dict]:
    """Return [{date, net_worth}] sorted by date from finance.csv, or [] if the file is absent."""
    if not FINANCE_CSV.exists():
        return []
    with FINANCE_CSV.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader)
        date_cols = header[1:]
        parsed_dates = [_parse_date(d) for d in date_cols]

        # Accumulate net worth per date index
        totals: dict[int, float] = {i: 0.0 for i in range(len(date_cols))}
        for row in reader:
            if not row or not row[0].strip():
                continue
            for i, val in enumerate(row[1:]):
                totals[i] += _parse_amount(val)

    result = []
    for i, d in enumerate(parsed_dates):
        if d:
            result.append({"date": d, "net_worth": round(totals[i], 2)})
    result.sort(key=lambda x: x["date"])
    return result


def latest_accounts_from_csv() -> list[dict]:
    """Return accounts seeded from the most recent CSV column."""
    if not FINANCE_CSV.exists():
        return []
    with FINANCE_CSV.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader)
        date_cols = header[1:]
        # Find rightmost non-empty date
        last_idx = len(date_cols) - 1
        while last_idx > 0 and not date_cols[last_idx].strip():
            last_idx -= 1
        last_date = _parse_date(date_cols[last_idx]) or date.today().isoformat()

        accounts = []
        for row in reader:
            if not row or not row[0].strip():
                continue
            name = row[0].strip()
            # Find the rightmost non-empty value for this account
            val = 0.0
            for idx in range(last_idx, -1, -1):
                raw = row[idx + 1] if idx + 1 < len(row) else ""
                if raw.strip():
                    val = _parse_amount(raw)
                    break
            accounts.append({
                "name": name,
                "balance": val,
                "type": _account_type(name),
                "institution": name,
                "last_updated": last_date,
            })
    return accounts


CASH_TYPE = "savings"


def current_net_worth(accounts: list[dict]) -> float:
    """Total of all balances, which are all entered in US dollars (overseas accounts
    are converted by hand before entry). Liabilities are entered as negative balances."""
    return round(sum(a["balance"] for a in accounts), 2)


def blended_return(accounts: list[dict], params: dict) -> dict:
    """One return rate for the whole net worth, weighted by today's split between
    cash (accounts of type 'savings', at the cash rate) and everything else (at the
    investment rate). The split is assumed to stay as it is today.
    """
    inv = float(params["investment_return_rate"])
    cash_rate = float(params.get("cash_return_rate", inv))
    total = sum(a["balance"] for a in accounts)
    cash = sum(a["balance"] for a in accounts if a.get("type") == CASH_TYPE)
    share = min(max(cash / total, 0.0), 1.0) if total > 0 else 0.0
    return {"cash_share": share, "rate": share * cash_rate + (1 - share) * inv}


def model_params(params: dict, accounts: list[dict]) -> dict:
    """The assumptions as the projection uses them: the stored ones, with the
    investment return replaced by the blended return for these accounts."""
    return {**params, "investment_return_rate": blended_return(accounts, params)["rate"]}


_PARAM_RANGES = {
    # name: (low, high) inclusive. Rates are fractions: 0.06 is 6%.
    "annual_salary": (0, 10_000_000),
    "annual_spending": (0, 10_000_000),
    "salary_growth_rate": (-0.2, 0.3),
    "inflation_rate": (-0.05, 0.3),
    "investment_return_rate": (-0.2, 0.3),
    "cash_return_rate": (-0.05, 0.3),
    "retirement_year": (2000, 2150),
    "retirement_spending_adj": (0, 2),
    "retirement_income": (0, 10_000_000),
    "retirement_income_start_year": (0, 2150),      # 0 = from the retirement year
    "retirement_tax_rate": (0, 0.9),
    "horizon_year": (2000, 2150),
}
_INT_PARAMS = {"retirement_year", "horizon_year", "retirement_income_start_year"}


def validate_params(raw: dict) -> dict:
    """Every assumption, checked to be a finite number in a sane range.

    The ranges mainly catch a rate typed as a percentage (6 instead of 0.06),
    which would otherwise be accepted and wreck the projection.
    """
    clean = {}
    for name, (low, high) in _PARAM_RANGES.items():
        try:
            value = float(raw[name])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"Invalid {name.replace('_', ' ')}")
        if not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{name.replace('_', ' ').capitalize()} must be between {low} and {high}")
        clean[name] = int(value) if name in _INT_PARAMS else value
    if 0 < clean["retirement_income_start_year"] < 2000:
        raise ValueError("Retirement income start year must be 0 or a calendar year")
    return clean


def as_of_date(accounts: list[dict], today: date) -> date:
    """The date the current balances describe: the newest `last_updated`, never later than today.

    The projection starts from this date, not from today, so balances that have
    not been updated for months are not treated as today's figure.
    """
    dates = []
    for a in accounts:
        try:
            dates.append(date.fromisoformat(str(a.get("last_updated", ""))[:10]))
        except ValueError:
            pass
    return min(max(dates), today) if dates else today


def merged_history(csv_history: list[dict], snapshots: list[dict],
                   as_of: date, net_worth: float, has_accounts: bool = True) -> list[dict]:
    """Net worth over time from every source, one figure per date, oldest first.

    Later sources win on the same date: finance.csv, then snapshots the site
    recorded, then the current balances (so the line always reaches the figure
    in the headline, even before the first snapshot is recorded).
    """
    by_date = {r["date"]: r["net_worth"] for r in csv_history}
    by_date.update({r["date"]: r["net_worth"] for r in snapshots})
    if has_accounts:
        by_date[as_of.isoformat()] = net_worth
    return [{"date": d, "net_worth": by_date[d]} for d in sorted(by_date)]


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:          # 29 February
        return day.replace(year=day.year - years, day=28)


def years_between(start: date, end: date) -> float:
    """Years from `start` to `end` (negative when `end` is earlier): whole
    anniversaries of `start`, plus the days left over as a fraction of 365."""
    whole = end.year - start.year
    anniversary = _years_before(start, -whole)
    if anniversary > end:
        whole -= 1
        anniversary = _years_before(start, -whole)
    return whole + (end - anniversary).days / 365


def todays_dollars(value: float, on: date, as_of: date, inflation: float) -> float:
    """`value` on date `on`, restated in the buying power of `as_of` at a constant inflation rate.

    Future figures shrink and past figures grow. This is the assumed rate from the
    projection settings applied both ways, not recorded CPI.
    """
    return value / (1 + inflation) ** years_between(as_of, on)


def _rest_of_year(start: date) -> float:
    """The fraction of `start`'s calendar year still to run, counting `start` itself (1.0 on 1 January)."""
    year_days = (date(start.year + 1, 1, 1) - date(start.year, 1, 1)).days
    return (date(start.year + 1, 1, 1) - start).days / year_days


def run_backward_projection(params: dict, start_net_worth: float, start: date) -> list[dict]:
    """The model run backwards from `start`: one point per year for 5 years, each
    on the anniversary of `start`, oldest first and ending with `start` itself."""
    salary = float(params["annual_salary"])
    spending = float(params["annual_spending"])
    salary_growth = float(params["salary_growth_rate"])
    inflation = float(params["inflation_rate"])
    inv_return = float(params["investment_return_rate"])

    rows = [{"year": start.year, "date": start.isoformat(), "net_worth": round(start_net_worth, 0)}]
    nw = start_net_worth
    for k in range(1, 6):
        # nw_prev = (nw_current - income_at_prev + spending_at_prev) / (1 + r)
        income_k = salary / ((1 + salary_growth) ** k)
        spending_k = spending / ((1 + inflation) ** k)
        nw = (nw - income_k + spending_k) / (1 + inv_return)
        rows.append({"year": start.year - k, "date": _years_before(start, k).isoformat(),
                     "net_worth": round(nw, 0)})

    rows.sort(key=lambda x: x["year"])
    return rows


def run_projection(params: dict, start_net_worth: float, start: date) -> list[dict]:
    """Net worth at the end of each calendar year from `start` to the horizon.

    The first row covers only what is left of `start`'s year: salary, spending,
    returns and the annual increases are all scaled to that fraction. Every later
    row is a full year. (Stepping a full year from `start` and labelling it with
    the same year put every figure a year ahead of the date it was shown at.)

    Working years: `annual_salary` is after tax, so saving is salary less spending.
    From `retirement_year`: income is `retirement_income` (before tax, in `start`
    dollars, rising with inflation), paid from `retirement_income_start_year` if
    that is later than retirement. `retirement_tax_rate` is taken from both that
    income and the withdrawals that cover the rest of the spending.
    """
    horizon = int(params["horizon_year"])
    retirement = int(params["retirement_year"])

    salary = float(params["annual_salary"])
    spending = float(params["annual_spending"])
    salary_growth = float(params["salary_growth_rate"])
    inflation = float(params["inflation_rate"])
    inv_return = float(params["investment_return_rate"])
    retirement_adj = float(params["retirement_spending_adj"])
    pension = float(params.get("retirement_income", 0.0))
    pension_from = max(int(params.get("retirement_income_start_year", 0) or 0), retirement)
    tax_rate = float(params.get("retirement_tax_rate", 0.0))

    net_worth = start_net_worth
    rows = []
    for year in range(start.year, horizon + 1):
        part = _rest_of_year(start) if year == start.year else 1.0
        spent = spending * part
        if year < retirement:
            income, tax = salary * part, 0.0        # salary is entered after tax
        else:
            # The pension is taxed, and whatever it does not cover is withdrawn. A
            # withdrawal is taxed too, so it is grossed up: to spend 80 at 20% tax, take 100.
            income = pension * part if year >= pension_from else 0.0
            shortfall = max(spent - income * (1 - tax_rate), 0.0)
            tax = income * tax_rate + shortfall * tax_rate / (1 - tax_rate)
        inv_growth = net_worth * ((1 + inv_return) ** part - 1)
        net_worth = net_worth + income - spent - tax + inv_growth
        rows.append({
            "year": year,
            "date": date(year, 12, 31).isoformat(),
            "part_year": part < 1.0,
            "income": round(income, 0),
            "spending": round(spent, 0),
            "tax": round(tax, 0),
            "investment_growth": round(inv_growth, 0),
            "net_worth": round(net_worth, 0),
            "real_net_worth": round(todays_dollars(net_worth, date(year, 12, 31), start, inflation), 0),
        })
        # Grow for next year
        salary *= (1 + salary_growth) ** part
        spending *= (1 + inflation) ** part
        pension *= (1 + inflation) ** part          # entered in today's dollars
        if year == retirement - 1:
            spending *= retirement_adj

    return rows


def chart_series(history: list[dict], backward: list[dict], forward: list[dict],
                 as_of: date, net_worth: float, inflation: float | None = None) -> dict:
    """The three lines of the projection chart as dated points.

    Everything is placed on its real date: recorded history over the 5 years up
    to `as_of`, the backward model on the anniversaries of `as_of`, and the
    projection starting at `as_of` and then at each year end. With `inflation`
    given, every point is restated in `as_of` dollars.
    """
    def point(iso: str, value: float) -> dict:
        if inflation is not None:
            value = round(todays_dollars(value, date.fromisoformat(iso), as_of, inflation), 0)
        return {"date": iso, "value": value}

    window_start = _years_before(as_of, 5).isoformat()
    return {
        "actual": [point(h["date"], h["net_worth"]) for h in history
                   if window_start <= h["date"] <= as_of.isoformat()],
        "backward": [point(r["date"], r["net_worth"]) for r in backward],
        "forward": [point(as_of.isoformat(), round(net_worth, 0))]
                   + [point(r["date"], r["net_worth"]) for r in forward],
    }
