"""
Unit tests for Milestone 1.6: Dashboard Service and SQL Aggregations.

Covers:
  1. All-time balance calculations.
  2. Income and expense aggregation.
  3. Monthly date filtering.
  4. Leap-year handling.
  5. Invalid month fallback.
  6. Category expense breakdown.
  7. Correct category percentages.
  8. Six consecutive monthly trend buckets.
  9. Zero-transaction months.
  10. Decimal precision and no float conversions.
  11. Negative net savings.
  12. Zero-income savings rate.
  13. Zero-expense category handling.
  14. User data isolation.
  15. Recent transaction ordering and limit.
  16. Empty dashboard data for new users.
"""
from datetime import date
from decimal import Decimal
import pytest

from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.auth_service import register_user
from app.services.dashboard_service import (
    get_all_time_balance,
    get_category_expense_breakdown,
    get_dashboard_data,
    get_monthly_trend,
    get_period_summary,
    get_recent_transactions,
    parse_selected_month,
)
from app.services.transaction_service import create_transaction


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def user_a(db):
    user, _ = register_user("user_a", "usera@example.com", "Password123")
    return user


@pytest.fixture()
def user_b(db):
    user, _ = register_user("user_b", "userb@example.com", "Password123")
    return user


@pytest.fixture()
def sys_categories(db):
    groceries = Category(name="Groceries", type="EXPENSE", user_id=None)
    utilities = Category(name="Utilities", type="EXPENSE", user_id=None)
    rent = Category(name="Housing & Rent", type="EXPENSE", user_id=None)
    salary = Category(name="Salary", type="INCOME", user_id=None)
    freelance = Category(name="Freelance", type="INCOME", user_id=None)

    db.session.add_all([groceries, utilities, rent, salary, freelance])
    db.session.commit()

    return {
        "groceries": groceries,
        "utilities": utilities,
        "rent": rent,
        "salary": salary,
        "freelance": freelance,
    }


# ---------------------------------------------------------------------------
# 1. All-Time Balance Calculations
# ---------------------------------------------------------------------------

def test_all_time_balance_calculations(user_a, sys_categories):
    """Calculates all-time cumulative income, expense, net balance, and count across all dates."""
    # Month 1: October 2026
    create_transaction(user_a.id, "INCOME", "4000.00", sys_categories["salary"].id, "2026-10-01")
    create_transaction(user_a.id, "EXPENSE", "1200.00", sys_categories["rent"].id, "2026-10-05")

    # Month 2: November 2026
    create_transaction(user_a.id, "INCOME", "1500.00", sys_categories["freelance"].id, "2026-11-10")
    create_transaction(user_a.id, "EXPENSE", "300.00", sys_categories["groceries"].id, "2026-11-12")

    result = get_all_time_balance(user_a.id)

    assert result["total_income"] == Decimal("5500.00")
    assert result["total_expense"] == Decimal("1500.00")
    assert result["net_balance"] == Decimal("4000.00")
    assert result["transaction_count"] == 4
    assert isinstance(result["net_balance"], Decimal)


# ---------------------------------------------------------------------------
# 2. Income and Expense Aggregation
# ---------------------------------------------------------------------------

def test_income_and_expense_aggregation(user_a, sys_categories):
    """Aggregates multiple income and expense entries accurately within a specific date range."""
    # November transactions
    create_transaction(user_a.id, "INCOME", "3000.00", sys_categories["salary"].id, "2026-11-01")
    create_transaction(user_a.id, "INCOME", "500.00", sys_categories["freelance"].id, "2026-11-15")
    create_transaction(user_a.id, "EXPENSE", "250.50", sys_categories["groceries"].id, "2026-11-10")
    create_transaction(user_a.id, "EXPENSE", "150.25", sys_categories["utilities"].id, "2026-11-20")

    result = get_period_summary(user_a.id, date(2026, 11, 1), date(2026, 11, 30))

    assert result["income"] == Decimal("3500.00")
    assert result["expense"] == Decimal("400.75")
    assert result["net_savings"] == Decimal("3099.25")
    assert result["transaction_count"] == 4


# ---------------------------------------------------------------------------
# 3. Monthly Date Filtering
# ---------------------------------------------------------------------------

def test_monthly_date_filtering(user_a, sys_categories):
    """Transactions strictly outside the date range boundary are excluded from period metrics."""
    # Before range (Oct 31)
    create_transaction(user_a.id, "INCOME", "1000.00", sys_categories["salary"].id, "2026-10-31")
    # Inside range (Nov 01 and Nov 30)
    create_transaction(user_a.id, "INCOME", "2000.00", sys_categories["salary"].id, "2026-11-01")
    create_transaction(user_a.id, "EXPENSE", "500.00", sys_categories["groceries"].id, "2026-11-30")
    # After range (Dec 01)
    create_transaction(user_a.id, "EXPENSE", "300.00", sys_categories["rent"].id, "2026-12-01")

    result = get_period_summary(user_a.id, date(2026, 11, 1), date(2026, 11, 30))

    assert result["income"] == Decimal("2000.00")
    assert result["expense"] == Decimal("500.00")
    assert result["net_savings"] == Decimal("1500.00")
    assert result["transaction_count"] == 2


# ---------------------------------------------------------------------------
# 4. Leap-Year Handling
# ---------------------------------------------------------------------------

def test_leap_year_handling(user_a, sys_categories):
    """Accurately calculates February boundaries for leap and non-leap years."""
    # Leap year 2024
    leap_info = parse_selected_month("2024-02")
    assert leap_info["start_date"] == date(2024, 2, 1)
    assert leap_info["end_date"] == date(2024, 2, 29)
    assert leap_info["display_name"] == "February 2024"

    # Non-leap year 2023
    non_leap_info = parse_selected_month("2023-02")
    assert non_leap_info["start_date"] == date(2023, 2, 1)
    assert non_leap_info["end_date"] == date(2023, 2, 28)
    assert non_leap_info["display_name"] == "February 2023"

    # Transaction on Feb 29, 2024 is included in period summary
    create_transaction(user_a.id, "EXPENSE", "99.00", sys_categories["groceries"].id, "2024-02-29")
    summary = get_period_summary(user_a.id, leap_info["start_date"], leap_info["end_date"])
    assert summary["expense"] == Decimal("99.00")


# ---------------------------------------------------------------------------
# 5. Invalid Month Fallback
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("invalid_input", [
    None,
    "",
    "   ",
    "2026-13",
    "2026-00",
    "invalid",
    "2026/11",
    "1899-12",
    "2101-01",
    12345,
])
def test_invalid_month_fallback(invalid_input):
    """Malformed or out-of-range month strings safely fall back to the reference/current month."""
    ref = date(2026, 11, 17)
    res = parse_selected_month(invalid_input, reference_date=ref)

    assert res["year"] == 2026
    assert res["month"] == 11
    assert res["start_date"] == date(2026, 11, 1)
    assert res["end_date"] == date(2026, 11, 30)
    assert res["month_str"] == "2026-11"
    assert res["display_name"] == "November 2026"


# ---------------------------------------------------------------------------
# 6. Category Expense Breakdown
# ---------------------------------------------------------------------------

def test_category_expense_breakdown(user_a, sys_categories):
    """Groups expenses by category and orders by total spent descending."""
    create_transaction(user_a.id, "EXPENSE", "600.00", sys_categories["rent"].id, "2026-11-05")
    create_transaction(user_a.id, "EXPENSE", "150.00", sys_categories["groceries"].id, "2026-11-10")
    create_transaction(user_a.id, "EXPENSE", "50.00", sys_categories["groceries"].id, "2026-11-15")
    create_transaction(user_a.id, "EXPENSE", "200.00", sys_categories["utilities"].id, "2026-11-20")
    # Income should be excluded
    create_transaction(user_a.id, "INCOME", "5000.00", sys_categories["salary"].id, "2026-11-01")

    breakdown = get_category_expense_breakdown(user_a.id, date(2026, 11, 1), date(2026, 11, 30))

    assert len(breakdown) == 3
    # Top expense: Housing & Rent ($600.00)
    assert breakdown[0]["category_name"] == "Housing & Rent"
    assert breakdown[0]["total_amount"] == Decimal("600.00")
    assert breakdown[0]["transaction_count"] == 1

    # Second: Utilities and Groceries tied at $200.00
    cat_names = [b["category_name"] for b in breakdown]
    assert "Groceries" in cat_names
    assert "Utilities" in cat_names
    groceries_item = next(b for b in breakdown if b["category_name"] == "Groceries")
    assert groceries_item["total_amount"] == Decimal("200.00")
    assert groceries_item["transaction_count"] == 2


# ---------------------------------------------------------------------------
# 7. Correct Category Percentages
# ---------------------------------------------------------------------------

def test_correct_category_percentages(user_a, sys_categories):
    """Computes exact category percentages of total period expenses without precision loss."""
    # Total = 500 + 300 + 200 = 1000
    create_transaction(user_a.id, "EXPENSE", "500.00", sys_categories["rent"].id, "2026-11-05")
    create_transaction(user_a.id, "EXPENSE", "300.00", sys_categories["groceries"].id, "2026-11-10")
    create_transaction(user_a.id, "EXPENSE", "200.00", sys_categories["utilities"].id, "2026-11-15")

    breakdown = get_category_expense_breakdown(user_a.id, date(2026, 11, 1), date(2026, 11, 30))

    assert breakdown[0]["percentage"] == Decimal("50.0")
    assert breakdown[1]["percentage"] == Decimal("30.0")
    assert breakdown[2]["percentage"] == Decimal("20.0")
    assert sum(b["percentage"] for b in breakdown) == Decimal("100.0")


# ---------------------------------------------------------------------------
# 8. Six Consecutive Monthly Trend Buckets
# ---------------------------------------------------------------------------

def test_six_consecutive_monthly_trend_buckets(user_a, sys_categories):
    """Returns exactly six consecutive monthly buckets in chronological order."""
    ref_date = date(2026, 11, 17)
    trend = get_monthly_trend(user_a.id, months=6, reference_date=ref_date)

    assert len(trend) == 6
    expected_months = ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
    assert [b["month_str"] for b in trend] == expected_months

    # Cross-year rollover test (ending in Feb 2027)
    cross_year_trend = get_monthly_trend(user_a.id, months=6, reference_date=date(2027, 2, 10))
    expected_cross = ["2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02"]
    assert [b["month_str"] for b in cross_year_trend] == expected_cross


# ---------------------------------------------------------------------------
# 9. Zero-Transaction Months in Trend
# ---------------------------------------------------------------------------

def test_zero_transaction_months(user_a, sys_categories):
    """Months with no transactions return zero Decimal amounts rather than missing entries."""
    # Transactions only in June and November
    create_transaction(user_a.id, "INCOME", "1000.00", sys_categories["salary"].id, "2026-06-15")
    create_transaction(user_a.id, "EXPENSE", "400.00", sys_categories["groceries"].id, "2026-11-05")

    trend = get_monthly_trend(user_a.id, months=6, reference_date=date(2026, 11, 30))
    assert len(trend) == 6

    # July (empty month)
    july = next(b for b in trend if b["month_str"] == "2026-07")
    assert july["income"] == Decimal("0.00")
    assert july["expense"] == Decimal("0.00")
    assert july["net_savings"] == Decimal("0.00")

    # November (active month)
    nov = next(b for b in trend if b["month_str"] == "2026-11")
    assert nov["income"] == Decimal("0.00")
    assert nov["expense"] == Decimal("400.00")
    assert nov["net_savings"] == Decimal("-400.00")


# ---------------------------------------------------------------------------
# 10. Decimal Precision & Zero Float Conversions
# ---------------------------------------------------------------------------

def test_decimal_precision(user_a, sys_categories):
    """Financial calculations maintain exact Decimal representation without float approximation errors."""
    create_transaction(user_a.id, "INCOME", "0.01", sys_categories["salary"].id, "2026-11-01")
    create_transaction(user_a.id, "INCOME", "0.02", sys_categories["salary"].id, "2026-11-02")
    create_transaction(user_a.id, "EXPENSE", "0.01", sys_categories["groceries"].id, "2026-11-03")

    summary = get_period_summary(user_a.id, date(2026, 11, 1), date(2026, 11, 30))

    assert summary["income"] == Decimal("0.03")
    assert summary["expense"] == Decimal("0.01")
    assert summary["net_savings"] == Decimal("0.02")
    assert isinstance(summary["income"], Decimal)
    assert not isinstance(summary["income"], float)


# ---------------------------------------------------------------------------
# 11. Negative Net Savings
# ---------------------------------------------------------------------------

def test_negative_net_savings_and_savings_rate(user_a, sys_categories):
    """When expenses exceed income, net savings is negative and savings rate is negative."""
    # Income $1000, Expense $1500 -> Net -$500, Savings rate -50.0%
    create_transaction(user_a.id, "INCOME", "1000.00", sys_categories["salary"].id, "2026-11-01")
    create_transaction(user_a.id, "EXPENSE", "1500.00", sys_categories["rent"].id, "2026-11-05")

    summary = get_period_summary(user_a.id, date(2026, 11, 1), date(2026, 11, 30))

    assert summary["net_savings"] == Decimal("-500.00")
    assert summary["savings_rate"] == Decimal("-50.0")


# ---------------------------------------------------------------------------
# 12. Zero-Income Savings Rate
# ---------------------------------------------------------------------------

def test_zero_income_savings_rate(user_a, sys_categories):
    """When income is zero and expenses exist, savings rate is 0.0% and does not raise ZeroDivisionError."""
    create_transaction(user_a.id, "EXPENSE", "250.00", sys_categories["groceries"].id, "2026-11-10")

    summary = get_period_summary(user_a.id, date(2026, 11, 1), date(2026, 11, 30))

    assert summary["income"] == Decimal("0.00")
    assert summary["expense"] == Decimal("250.00")
    assert summary["net_savings"] == Decimal("-250.00")
    assert summary["savings_rate"] == Decimal("0.0")


# ---------------------------------------------------------------------------
# 13. Zero-Expense Category Handling
# ---------------------------------------------------------------------------

def test_zero_expense_category_handling(user_a, sys_categories):
    """When period expenses are zero, category breakdown returns empty list with no division by zero."""
    # Only income recorded
    create_transaction(user_a.id, "INCOME", "3000.00", sys_categories["salary"].id, "2026-11-01")

    breakdown = get_category_expense_breakdown(user_a.id, date(2026, 11, 1), date(2026, 11, 30))

    assert breakdown == []


# ---------------------------------------------------------------------------
# 14. User Data Isolation
# ---------------------------------------------------------------------------

def test_user_data_isolation(user_a, user_b, sys_categories):
    """Queries strictly isolate tenants; User B's transactions never pollute User A's dashboard."""
    # User A transactions
    create_transaction(user_a.id, "INCOME", "2000.00", sys_categories["salary"].id, "2026-11-01")
    create_transaction(user_a.id, "EXPENSE", "500.00", sys_categories["groceries"].id, "2026-11-05")

    # User B transactions
    create_transaction(user_b.id, "INCOME", "8000.00", sys_categories["salary"].id, "2026-11-01")
    create_transaction(user_b.id, "EXPENSE", "4000.00", sys_categories["rent"].id, "2026-11-05")

    # Metrics for User A
    bal_a = get_all_time_balance(user_a.id)
    sum_a = get_period_summary(user_a.id, date(2026, 11, 1), date(2026, 11, 30))
    cat_a = get_category_expense_breakdown(user_a.id, date(2026, 11, 1), date(2026, 11, 30))

    assert bal_a["total_income"] == Decimal("2000.00")
    assert bal_a["total_expense"] == Decimal("500.00")
    assert bal_a["net_balance"] == Decimal("1500.00")
    assert sum_a["income"] == Decimal("2000.00")
    assert sum_a["expense"] == Decimal("500.00")
    assert len(cat_a) == 1
    assert cat_a[0]["category_name"] == "Groceries"
    assert cat_a[0]["total_amount"] == Decimal("500.00")

    # Metrics for User B
    bal_b = get_all_time_balance(user_b.id)
    assert bal_b["total_income"] == Decimal("8000.00")
    assert bal_b["total_expense"] == Decimal("4000.00")
    assert bal_b["net_balance"] == Decimal("4000.00")


# ---------------------------------------------------------------------------
# 15. Recent Transaction Ordering and Limit
# ---------------------------------------------------------------------------

def test_recent_transaction_ordering_and_limit(user_a, sys_categories):
    """Retrieves up to 5 most recent transactions ordered by transaction_date desc, id desc."""
    tx_ids = []
    for day in range(1, 9):  # 8 transactions
        tx, _ = create_transaction(
            user_a.id,
            "EXPENSE",
            f"{day}.00",
            sys_categories["groceries"].id,
            f"2026-11-0{day}",
            description=f"Tx day {day}",
        )
        tx_ids.append(tx.id)

    recent = get_recent_transactions(user_a.id, limit=5)

    assert len(recent) == 5
    # Most recent should be day 8, 7, 6, 5, 4
    descriptions = [t.description for t in recent]
    assert descriptions == [
        "Tx day 8",
        "Tx day 7",
        "Tx day 6",
        "Tx day 5",
        "Tx day 4",
    ]


# ---------------------------------------------------------------------------
# 16. Empty Dashboard Data for New Users
# ---------------------------------------------------------------------------

def test_empty_dashboard_data(user_a):
    """A user with no transactions receives valid zeroed structures and empty flags."""
    ref_date = date(2026, 11, 17)
    data = get_dashboard_data(user_a.id, selected_month="2026-11", reference_date=ref_date)

    assert data["has_any_transactions"] is False
    assert data["has_period_transactions"] is False
    assert data["all_time"]["total_income"] == Decimal("0.00")
    assert data["all_time"]["total_expense"] == Decimal("0.00")
    assert data["all_time"]["net_balance"] == Decimal("0.00")
    assert data["period_summary"]["income"] == Decimal("0.00")
    assert data["period_summary"]["expense"] == Decimal("0.00")
    assert data["period_summary"]["net_savings"] == Decimal("0.00")
    assert data["period_summary"]["savings_rate"] == Decimal("0.0")
    assert data["category_breakdown"] == []
    assert len(data["monthly_trend"]) == 6
    assert data["recent_transactions"] == []
