from __future__ import annotations

import csv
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


def current_net_worth(accounts: list[dict]) -> float:
    return round(sum(a["balance"] for a in accounts), 2)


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
    """
    horizon = int(params["horizon_year"])
    retirement = int(params["retirement_year"])

    salary = float(params["annual_salary"])
    spending = float(params["annual_spending"])
    salary_growth = float(params["salary_growth_rate"])
    inflation = float(params["inflation_rate"])
    inv_return = float(params["investment_return_rate"])
    retirement_adj = float(params["retirement_spending_adj"])

    net_worth = start_net_worth
    rows = []
    for year in range(start.year, horizon + 1):
        part = _rest_of_year(start) if year == start.year else 1.0
        income = salary * part if year < retirement else 0.0
        spent = spending * part
        inv_growth = net_worth * ((1 + inv_return) ** part - 1)
        net_worth = net_worth + income - spent + inv_growth
        rows.append({
            "year": year,
            "date": date(year, 12, 31).isoformat(),
            "part_year": part < 1.0,
            "income": round(income, 0),
            "spending": round(spent, 0),
            "investment_growth": round(inv_growth, 0),
            "net_worth": round(net_worth, 0),
        })
        # Grow for next year
        salary *= (1 + salary_growth) ** part
        spending *= (1 + inflation) ** part
        if year == retirement - 1:
            spending *= retirement_adj

    return rows


def chart_series(history: list[dict], backward: list[dict], forward: list[dict],
                 as_of: date, net_worth: float) -> dict:
    """The three lines of the projection chart as dated points.

    Everything is placed on its real date: recorded history over the 5 years up
    to `as_of`, the backward model on the anniversaries of `as_of`, and the
    projection starting at `as_of` and then at each year end.
    """
    window_start = _years_before(as_of, 5).isoformat()
    return {
        "actual": [{"date": h["date"], "value": h["net_worth"]} for h in history
                   if window_start <= h["date"] <= as_of.isoformat()],
        "backward": [{"date": r["date"], "value": r["net_worth"]} for r in backward],
        "forward": [{"date": as_of.isoformat(), "value": round(net_worth, 0)}]
                   + [{"date": r["date"], "value": r["net_worth"]} for r in forward],
    }
