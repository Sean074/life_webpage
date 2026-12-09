"""Regression tests for the net-worth projections.

Expected values are worked by hand in the comments so they can be audited
without trusting the code under test.
"""
from datetime import date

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


def test_current_net_worth_sums_balances_including_liabilities():
    accounts = [{"balance": 1000.50}, {"balance": 250.25}, {"balance": -300.00}]
    assert wealth.current_net_worth(accounts) == 950.75


def test_load_history_without_finance_csv(monkeypatch, tmp_path):
    # A fresh deploy or restore has no data/finance.csv; the Wealth page must still render.
    monkeypatch.setattr(wealth, "FINANCE_CSV", tmp_path / "finance.csv")
    assert wealth.load_history() == []
