"""Regression tests for the net-worth projections.

Expected values are worked by hand in the comments so they can be audited
without trusting the code under test.
"""
from datetime import date

import pytest

from app.services import wealth

# A start on 1 January makes the first row a full year, so the simple hand sums apply.
JAN1 = date(2030, 1, 1)
CY = JAN1.year


def _params(**overrides):
    base = {
        "annual_salary": 100_000,
        "annual_spending": 60_000,
        "salary_growth_rate": 0.0,
        "inflation_rate": 0.0,
        "investment_return_rate": 0.10,
        "retirement_year": CY + 10,
        "retirement_spending_adj": 1.0,
        "horizon_year": CY + 2,
    }
    base.update(overrides)
    return base


def test_forward_projection_flat_rates():
    # Start 100,000 on 1 Jan. Each year: growth = nw * 10%, then nw += 100,000 - 60,000 + growth.
    #   year 0: growth 10,000 -> 100,000 + 40,000 + 10,000 = 150,000
    #   year 1: growth 15,000 -> 150,000 + 40,000 + 15,000 = 205,000
    #   year 2: growth 20,500 -> 205,000 + 40,000 + 20,500 = 265,500
    rows = wealth.run_projection(_params(), 100_000, JAN1)
    assert [r["year"] for r in rows] == [CY, CY + 1, CY + 2]
    assert [r["date"] for r in rows] == ["2030-12-31", "2031-12-31", "2032-12-31"]
    assert [r["part_year"] for r in rows] == [False, False, False]
    assert [r["income"] for r in rows] == [100_000, 100_000, 100_000]
    assert [r["spending"] for r in rows] == [60_000, 60_000, 60_000]
    assert [r["investment_growth"] for r in rows] == [10_000, 15_000, 20_500]
    assert [r["net_worth"] for r in rows] == [150_000, 205_000, 265_500]


def test_forward_projection_retirement_cuts_income_and_adjusts_spending():
    # Start 0 on 1 Jan, no growth, no inflation, no return. Retire next year, spending x0.8 at retirement.
    #   year 0 (working):  0 + 100,000 - 50,000 = 50,000; spending becomes 40,000 for retirement
    #   year 1 (retired):  50,000 + 0 - 40,000 = 10,000
    #   year 2 (retired):  10,000 + 0 - 40,000 = -30,000
    params = _params(
        annual_spending=50_000, investment_return_rate=0.0,
        retirement_year=CY + 1, retirement_spending_adj=0.8, horizon_year=CY + 2,
    )
    rows = wealth.run_projection(params, 0, JAN1)
    assert [r["income"] for r in rows] == [100_000, 0, 0]
    assert [r["spending"] for r in rows] == [50_000, 40_000, 40_000]
    assert [r["net_worth"] for r in rows] == [50_000, 10_000, -30_000]


def test_forward_projection_first_row_covers_only_the_rest_of_the_year():
    # 2028 is a leap year (366 days). From 2 July there are 183 days left, exactly half.
    # Return 21% a year is 10% for half a year (1.21 ** 0.5 = 1.1).
    #   2028 (half):  income 50,000, spending 30,000, growth 100,000 * 10% = 10,000 -> 130,000
    #   2029 (full):  growth 130,000 * 21% = 27,300 -> 130,000 + 40,000 + 27,300 = 197,300
    start = date(2028, 7, 2)
    params = _params(investment_return_rate=0.21, retirement_year=2040, horizon_year=2029)
    rows = wealth.run_projection(params, 100_000, start)
    assert [r["year"] for r in rows] == [2028, 2029]
    assert [r["part_year"] for r in rows] == [True, False]
    assert [r["income"] for r in rows] == [50_000, 100_000]
    assert [r["spending"] for r in rows] == [30_000, 60_000]
    assert [r["investment_growth"] for r in rows] == [10_000, 27_300]
    assert [r["net_worth"] for r in rows] == [130_000, 197_300]

    # Salary growth and inflation of 21% a year are likewise 10% for the half year:
    #   2029: income 110,000, spending 66,000 -> 130,000 + 44,000 + 27,300 = 201,300
    params = _params(investment_return_rate=0.21, salary_growth_rate=0.21, inflation_rate=0.21,
                     retirement_year=2040, horizon_year=2029)
    rows = wealth.run_projection(params, 100_000, start)
    assert [r["income"] for r in rows] == [50_000, 110_000]
    assert [r["spending"] for r in rows] == [30_000, 66_000]
    assert rows[1]["net_worth"] == 201_300


def test_projection_late_in_the_year_does_not_add_a_whole_year():
    # The bug this replaces: on 9 Dec the row labelled 2026 added a full year, and the
    # chart then skipped that row, so the first step after "today" held two years of growth.
    # 9 Dec to 1 Jan is 23 of 365 days:
    #   income   100,000 * 23/365 = 6,301.37
    #   spending  60,000 * 23/365 = 3,780.82
    #   growth   100,000 * (1.1 ** (23/365) - 1) = 602.39
    #   net worth 100,000 + 6,301.37 - 3,780.82 + 602.39 = 103,122.94 -> 103,123
    start = date(2026, 12, 9)
    rows = wealth.run_projection(_params(horizon_year=2027), 100_000, start)
    assert rows[0]["net_worth"] == 103_123
    # 2027 (full): rates are flat, so 103,122.94 * 1.1 + 40,000 = 153,435.23
    assert rows[1]["net_worth"] == 153_435

    # The chart draws the start and then every row: nothing is dropped or doubled up.
    series = wealth.chart_series([], [], rows, start, 100_000)
    assert series["forward"] == [
        {"date": "2026-12-09", "value": 100_000},
        {"date": "2026-12-31", "value": 103_123},
        {"date": "2027-12-31", "value": 153_435},
    ]


def test_backward_projection_flat_rates():
    # Start 150,000. Each step back: nw = (nw - 100,000 + 60,000) / 1.1
    #   1 back: 110,000 / 1.1 = 100,000
    #   2 back:  60,000 / 1.1 =  54,545.45 -> 54,545
    #   3 back: (54,545.45 - 40,000) / 1.1 = 14,545.45 / 1.1 = 13,223.14 -> 13,223
    #   4 back: (13,223.14 - 40,000) / 1.1 = -26,776.86 / 1.1 = -24,342.60 -> -24,343
    #   5 back: (-24,342.60 - 40,000) / 1.1 = -64,342.60 / 1.1 = -58,493.27 -> -58,493
    start = date(2026, 12, 9)
    rows = wealth.run_backward_projection(_params(), 150_000, start)
    assert [r["year"] for r in rows] == [2021, 2022, 2023, 2024, 2025, 2026]
    # each point sits on the anniversary of the start date
    assert [r["date"] for r in rows] == [f"{y}-12-09" for y in range(2021, 2027)]
    assert [r["net_worth"] for r in rows] == [-58_493, -24_343, 13_223, 54_545, 100_000, 150_000]
    # 29 February has no anniversary in a common year
    assert wealth.run_backward_projection(_params(), 0, date(2028, 2, 29))[-2]["date"] == "2027-02-28"


def test_backward_inverts_forward_when_rates_are_flat():
    # With zero salary growth and inflation the backward model is the exact inverse
    # of one full forward year, so running forward then backward recovers the start.
    params = _params(investment_return_rate=0.07, horizon_year=CY)
    start = 123_456.0
    forward = wealth.run_projection(params, start, JAN1)[0]["net_worth"]
    back = wealth.run_backward_projection(params, forward, date(CY, 12, 31))
    one_year_back = next(r["net_worth"] for r in back if r["year"] == CY - 1)
    assert abs(one_year_back - start) <= 1  # rows are rounded to whole dollars


def test_as_of_date_is_the_newest_balance_date_but_never_in_the_future():
    today = date(2026, 12, 9)
    accounts = [{"last_updated": "2026-02-28"}, {"last_updated": "2026-04-22"}, {"last_updated": "bad"}]
    assert wealth.as_of_date(accounts, today) == date(2026, 4, 22)
    assert wealth.as_of_date([{"last_updated": "2027-01-01"}], today) == today
    assert wealth.as_of_date([], today) == today


def test_merged_history_prefers_snapshots_then_current_balances():
    csv_rows = [{"date": "2025-11-01", "net_worth": 100.0}, {"date": "2026-02-28", "net_worth": 200.0}]
    snapshots = [{"date": "2026-02-28", "net_worth": 210.0}, {"date": "2026-06-30", "net_worth": 300.0}]
    assert wealth.merged_history(csv_rows, snapshots, date(2026, 6, 30), 305.0) == [
        {"date": "2025-11-01", "net_worth": 100.0},
        {"date": "2026-02-28", "net_worth": 210.0},      # snapshot replaces the CSV figure
        {"date": "2026-06-30", "net_worth": 305.0},      # current balances replace the snapshot
    ]
    # no accounts: nothing is invented for today
    assert wealth.merged_history(csv_rows, [], date(2026, 12, 9), 0.0, has_accounts=False) == csv_rows


def test_chart_series_keeps_history_on_its_own_dates_within_five_years():
    history = [{"date": "2021-12-08", "net_worth": 1.0}, {"date": "2021-12-09", "net_worth": 2.0},
               {"date": "2025-11-01", "net_worth": 3.0}, {"date": "2026-12-09", "net_worth": 4.0}]
    series = wealth.chart_series(history, [], [], date(2026, 12, 9), 4.0)
    assert series["actual"] == [{"date": "2021-12-09", "value": 2.0}, {"date": "2025-11-01", "value": 3.0},
                                {"date": "2026-12-09", "value": 4.0}]


def test_years_between():
    assert wealth.years_between(date(2026, 12, 31), date(2026, 12, 31)) == 0
    assert wealth.years_between(date(2026, 12, 31), date(2028, 12, 31)) == 2
    assert wealth.years_between(date(2026, 12, 9), date(2026, 12, 31)) == 22 / 365
    assert wealth.years_between(date(2026, 12, 9), date(2025, 12, 9)) == -1
    # 9 Jun 2025 is 182 days after the 9 Dec 2024 anniversary: -2 + 182/365
    assert wealth.years_between(date(2026, 12, 9), date(2025, 6, 9)) == -2 + 182 / 365


def test_todays_dollars_shrinks_the_future_and_grows_the_past():
    as_of = date(2026, 12, 31)
    # 10% inflation: 121 in two years buys what 100 does now; 100 a year ago bought what 110 does now.
    assert round(wealth.todays_dollars(121, date(2028, 12, 31), as_of, 0.10), 6) == 100
    assert round(wealth.todays_dollars(100, date(2025, 12, 31), as_of, 0.10), 6) == 110
    assert wealth.todays_dollars(500, as_of, as_of, 0.10) == 500


def test_projection_rows_carry_todays_dollars():
    # Start 100,000 on 31 Dec 2026, no return, no salary growth, 10% inflation.
    #   2026 (1 day of 365): income 273.97, spending 164.38 -> 100,109.59; same day, so no adjustment
    #   spending for 2027: 60,000 * 1.1 ** (1/365) = 60,015.67
    #   2027: 100,109.59 + 100,000 - 60,015.67 = 140,093.92; one year on, / 1.1 = 127,358.11
    params = _params(investment_return_rate=0.0, inflation_rate=0.10, retirement_year=2040, horizon_year=2027)
    rows = wealth.run_projection(params, 100_000, date(2026, 12, 31))
    assert [r["net_worth"] for r in rows] == [100_110, 140_094]
    assert [r["real_net_worth"] for r in rows] == [100_110, 127_358]


def test_chart_series_in_todays_dollars_adjusts_every_line():
    as_of = date(2026, 12, 31)
    history = [{"date": "2025-12-31", "net_worth": 100.0}]
    backward = [{"date": "2025-12-31", "net_worth": 200.0}]
    forward = [{"date": "2027-12-31", "net_worth": 121.0}, {"date": "2028-12-31", "net_worth": 121.0}]
    series = wealth.chart_series(history, backward, forward, as_of, 1000.0, inflation=0.10)
    assert series["actual"] == [{"date": "2025-12-31", "value": 110.0}]       # 100 * 1.1
    assert series["backward"] == [{"date": "2025-12-31", "value": 220.0}]     # 200 * 1.1
    assert series["forward"] == [
        {"date": "2026-12-31", "value": 1000.0},                              # the start is unchanged
        {"date": "2027-12-31", "value": 110.0},                               # 121 / 1.1
        {"date": "2028-12-31", "value": 100.0},                               # 121 / 1.21
    ]


def test_retirement_income_and_tax():
    # Already retired on 1 Jan, no return, no inflation. Spending 50,000, pension 20,000 before tax, tax 20%.
    #   pension after tax 16,000, so 34,000 must come from savings; grossed up: 34,000 / 0.8 = 42,500
    #   tax = 4,000 on the pension + 8,500 on the withdrawal = 12,500
    #   net worth 1,000,000 + 20,000 - 50,000 - 12,500 = 957,500
    params = _params(annual_spending=50_000, investment_return_rate=0.0, retirement_year=CY,
                     retirement_income=20_000, retirement_tax_rate=0.2, horizon_year=CY)
    row = wealth.run_projection(params, 1_000_000, JAN1)[0]
    assert (row["income"], row["spending"], row["tax"], row["net_worth"]) == (20_000, 50_000, 12_500, 957_500)

    # A pension larger than spending leaves a surplus: 100,000 - 20,000 tax - 50,000 = +30,000
    params["retirement_income"] = 100_000
    row = wealth.run_projection(params, 1_000_000, JAN1)[0]
    assert (row["tax"], row["net_worth"]) == (20_000, 1_030_000)

    # The pension is in today's dollars, so it rises with inflation like spending (10%):
    #   year 2: pension 22,000 (17,600 after tax), spending 55,000, shortfall 37,400
    #   tax = 4,400 + 37,400 * 0.25 = 13,750; net worth 957,500 + 22,000 - 55,000 - 13,750 = 910,750
    params.update(retirement_income=20_000, inflation_rate=0.10, horizon_year=CY + 1)
    rows = wealth.run_projection(params, 1_000_000, JAN1)
    assert (rows[1]["income"], rows[1]["spending"], rows[1]["tax"], rows[1]["net_worth"]) == (
        22_000, 55_000, 13_750, 910_750)


def test_pension_can_start_later_than_retirement():
    # Retired from CY, pension from CY + 1. No return, no inflation, no tax, spending 50,000.
    #   CY:      no pension -> 1,000,000 - 50,000 = 950,000
    #   CY + 1:  pension 20,000 -> 950,000 + 20,000 - 50,000 = 920,000
    params = _params(annual_spending=50_000, investment_return_rate=0.0, retirement_year=CY,
                     retirement_income=20_000, retirement_income_start_year=CY + 1, horizon_year=CY + 1)
    rows = wealth.run_projection(params, 1_000_000, JAN1)
    assert [r["income"] for r in rows] == [0, 20_000]
    assert [r["net_worth"] for r in rows] == [950_000, 920_000]
    # a start year before retirement (or 0) means it is paid from retirement, never earlier
    for early in (0, CY - 5):
        params["retirement_income_start_year"] = early
        assert wealth.run_projection(params, 1_000_000, JAN1)[0]["income"] == 20_000


def test_working_years_pay_no_modelled_tax_and_get_no_pension():
    # Salary is entered after tax, and the pension only starts at retirement.
    params = _params(retirement_income=20_000, retirement_tax_rate=0.2, horizon_year=CY)
    row = wealth.run_projection(params, 100_000, JAN1)[0]
    assert (row["income"], row["tax"], row["net_worth"]) == (100_000, 0, 150_000)


def test_blended_return_weights_cash_and_investments():
    params = {"investment_return_rate": 0.06, "cash_return_rate": 0.02}
    # 250 of 1,000 is cash: 25% at 2% + 75% at 6% = 5%
    accounts = [{"balance": 250.0, "type": "savings"}, {"balance": 750.0, "type": "investment"}]
    blend = wealth.blended_return(accounts, params)
    assert blend["cash_share"] == 0.25 and round(blend["rate"], 6) == 0.05
    # two cash accounts making up half the total: 50% at 2% + 50% at 6% = 4%
    accounts = [{"balance": 300.0, "type": "savings"}, {"balance": 200.0, "type": "savings"},
                {"balance": 500.0, "type": "retirement"}]
    blend = wealth.blended_return(accounts, params)
    assert blend["cash_share"] == 0.5 and round(blend["rate"], 6) == 0.04
    # nothing to weight by: fall back to the investment rate
    assert wealth.blended_return([], params) == {"cash_share": 0.0, "rate": 0.06}
    assert wealth.model_params(params, accounts)["investment_return_rate"] == blend["rate"]


def test_validate_params_rejects_rates_typed_as_percentages():
    good = {"annual_salary": "160000", "annual_spending": 90000, "salary_growth_rate": 0.025,
            "inflation_rate": 0.035, "investment_return_rate": 0.06, "cash_return_rate": 0.03,
            "retirement_year": 2030.0, "retirement_spending_adj": 0.79, "retirement_income": 24000,
            "retirement_tax_rate": 0.15, "horizon_year": 2074, "retirement_income_start_year": 0}
    clean = wealth.validate_params(good)
    assert clean["annual_salary"] == 160000.0 and clean["retirement_year"] == 2030
    assert isinstance(clean["horizon_year"], int)
    for name, bad in (("investment_return_rate", 6), ("inflation_rate", 3.5), ("retirement_tax_rate", 15),
                      ("retirement_spending_adj", 3), ("annual_salary", float("nan")), ("annual_spending", -1),
                      ("cash_return_rate", "abc"), ("retirement_income_start_year", 59.5)):
        with pytest.raises(ValueError):
            wealth.validate_params({**good, name: bad})
    with pytest.raises(ValueError):
        wealth.validate_params({k: v for k, v in good.items() if k != "retirement_income"})


def test_current_net_worth_sums_balances_including_liabilities():
    accounts = [{"balance": 1000.50}, {"balance": 250.25}, {"balance": -300.00}]
    assert wealth.current_net_worth(accounts) == 950.75


def test_load_history_without_finance_csv(monkeypatch, tmp_path):
    # A fresh deploy or restore has no data/finance.csv; the Wealth page must still render.
    monkeypatch.setattr(wealth, "FINANCE_CSV", tmp_path / "finance.csv")
    assert wealth.load_history() == []
