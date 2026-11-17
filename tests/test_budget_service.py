"""
Unit tests for Milestone 1.7 — Stage 1: Backend Budget Service.

Covers:
  1. Month Parsing:
     - Valid standard month format.
     - Invalid formats and out-of-range calendar bounds.
     - Fallback for missing/None inputs.
     - Leap-year February boundaries.
     - December-to-January and January-to-December year transitions.
     - Future month planning capability.
  2. Budget CRUD:
     - Successful creation and Numeric precision preservation.
     - Service and database-level duplicate prevention.
     - Rejection of invalid monetary values (negative, zero, empty, whitespace).
     - Rejection of more than two decimal places (including trailing zeros e.g. 10.500).
     - Strict rejection of float types.
     - Rejection of nonexistent or foreign categories.
     - Rejection of INCOME categories.
     - Successful budget update (amount and category).
     - Successful budget deletion without affecting categories or transactions.
     - Multi-tenant isolation for get, update, and delete operations.
  3. Category Dropdown Availability:
     - Filtering out categories already budgeted in the month.
     - Retaining currently assigned category when editing.
     - Exclusion of INCOME categories.
  4. Spending Aggregations & Status Evaluation:
     - Zero transactions (spent = $0.00, status = NORMAL).
     - Partial spending below 80% (status = NORMAL).
     - Exactly 80.0% spending (status = WARNING).
     - Spending between 80% and 100% (status = WARNING).
     - Exactly 100.0% spending (spent = allocated, remaining = $0.00, status = EXHAUSTED).
     - Overspending > 100.0% (remaining < 0, status = OVERSPENT).
     - Multi-category aggregation, monthly totals, and status counts.
     - Strict exclusion of INCOME transactions.
     - Multi-tenant data isolation (other users' transactions never counted).
     - Strict calendar date boundaries (prior/next month transactions excluded).
     - Dynamic recalculation on transaction creation, modification, and deletion.
  5. Copy Previous Month Budgets:
     - Normal month rollover (e.g. October to November).
     - Year transition rollover (December to January).
     - Skipping categories already budgeted in the target month.
     - Handling empty previous month.
     - Handling scenario where all categories already exist in target month.
     - Transaction rollback on unexpected database failure.
"""
from datetime import date
from decimal import Decimal
from unittest.mock import patch
import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models.budget import Budget
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.auth_service import register_user
from app.services.budget_service import (
    STATUS_EXHAUSTED,
    STATUS_NORMAL,
    STATUS_OVERSPENT,
    STATUS_WARNING,
    copy_previous_month_budgets,
    create_budget,
    delete_budget,
    determine_budget_status,
    get_available_expense_categories_for_budget,
    get_budget_by_id,
    get_monthly_budget_summary,
    parse_budget_month,
    update_budget,
)
from app.services.transaction_service import (
    create_transaction,
    delete_transaction,
    update_transaction,
)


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
    rent = Category(name="Housing & Rent", type="EXPENSE", user_id=None)
    utilities = Category(name="Utilities", type="EXPENSE", user_id=None)
    salary = Category(name="Salary", type="INCOME", user_id=None)

    db.session.add_all([groceries, rent, utilities, salary])
    db.session.commit()

    return {
        "groceries": groceries,
        "rent": rent,
        "utilities": utilities,
        "salary": salary,
    }


@pytest.fixture()
def user_category_a(db, user_a):
    cat = Category(name="Alice Hobbies", type="EXPENSE", user_id=user_a.id)
    db.session.add(cat)
    db.session.commit()
    return cat


# ---------------------------------------------------------------------------
# 1. Month Parsing Tests
# ---------------------------------------------------------------------------

def test_parse_budget_month_valid():
    """Valid YYYY-MM string correctly produces boundaries, navigation strings, and names."""
    res = parse_budget_month("2026-11")
    assert res["year"] == 2026
    assert res["month"] == 11
    assert res["start_date"] == date(2026, 11, 1)
    assert res["end_date"] == date(2026, 11, 30)
    assert res["month_str"] == "2026-11"
    assert res["display_name"] == "November 2026"
    assert res["short_name"] == "Nov 2026"
    assert res["prev_month_str"] == "2026-10"
    assert res["next_month_str"] == "2026-12"


@pytest.mark.parametrize("invalid_input", [
    "invalid",
    "2026-13",
    "2026-00",
    "2026/11",
    "1999-12",  # Before year 2000
    "2150-01",  # Past year 2100
    "",
    None,
])
def test_parse_budget_month_fallback(invalid_input):
    """Invalid or missing inputs safely fall back to the reference/current month."""
    ref = date(2026, 6, 15)
    res = parse_budget_month(invalid_input, reference_date=ref)
    assert res["year"] == 2026
    assert res["month"] == 6
    assert res["start_date"] == date(2026, 6, 1)
    assert res["end_date"] == date(2026, 6, 30)
    assert res["display_name"] == "June 2026"


def test_parse_budget_month_leap_year():
    """February end date is calculated accurately for leap years (29) vs common years (28)."""
    leap = parse_budget_month("2024-02")
    assert leap["end_date"] == date(2024, 2, 29)

    common = parse_budget_month("2023-02")
    assert common["end_date"] == date(2023, 2, 28)


def test_parse_budget_month_year_transitions():
    """Year transitions across January and December correctly compute previous and next months."""
    # January transition -> previous month is December of previous year
    jan = parse_budget_month("2026-01")
    assert jan["prev_month_str"] == "2025-12"
    assert jan["prev_year"] == 2025
    assert jan["prev_month"] == 12
    assert jan["next_month_str"] == "2026-02"

    # December transition -> next month is January of next year
    dec = parse_budget_month("2026-12")
    assert dec["prev_month_str"] == "2026-11"
    assert dec["next_month_str"] == "2027-01"
    assert dec["next_year"] == 2027
    assert dec["next_month"] == 1


def test_parse_budget_month_allows_future_months():
    """Budget planning allows selecting future months relative to today."""
    ref = date(2026, 5, 1)
    future = parse_budget_month("2026-11", reference_date=ref)
    assert future["year"] == 2026
    assert future["month"] == 11
    assert future["display_name"] == "November 2026"


# ---------------------------------------------------------------------------
# 2. Budget CRUD Tests
# ---------------------------------------------------------------------------

def test_create_budget_success(user_a, sys_categories):
    """User can create a budget for an accessible expense category."""
    budget, error = create_budget(
        user_id=user_a.id,
        category_id=sys_categories["groceries"].id,
        amount_raw="450.50",
        year=2026,
        month=11,
    )
    assert error is None
    assert budget is not None
    assert budget.id is not None
    assert budget.amount == Decimal("450.50")
    assert budget.month == 11
    assert budget.year == 2026
    assert budget.user_id == user_a.id
    assert budget.category_id == sys_categories["groceries"].id


def test_create_budget_duplicate_prevention(user_a, sys_categories):
    """Creating a second budget for the same user, category, and month returns a friendly error."""
    budget1, err1 = create_budget(
        user_id=user_a.id,
        category_id=sys_categories["groceries"].id,
        amount_raw="300.00",
        year=2026,
        month=11,
    )
    assert err1 is None
    assert budget1 is not None

    budget2, err2 = create_budget(
        user_id=user_a.id,
        category_id=sys_categories["groceries"].id,
        amount_raw="400.00",
        year=2026,
        month=11,
    )
    assert budget2 is None
    assert "already exists" in err2


@pytest.mark.parametrize("invalid_amount, expected_err", [
    ("-50.00", "greater than zero"),
    ("0.00", "greater than zero"),
    ("0", "greater than zero"),
    ("", "Amount is required"),
    ("   ", "Amount is required"),
    ("not-a-number", "valid numeric"),
    ("NaN", "finite"),
    ("Inf", "finite"),
])
def test_create_budget_invalid_amounts(user_a, sys_categories, invalid_amount, expected_err):
    """Non-positive, empty, or non-numeric monetary amounts are strictly rejected."""
    budget, err = create_budget(
        user_id=user_a.id,
        category_id=sys_categories["groceries"].id,
        amount_raw=invalid_amount,
        year=2026,
        month=11,
    )
    assert budget is None
    assert expected_err in err


@pytest.mark.parametrize("decimal_str", [
    "10.555",
    "10.500",  # Trailing zero beyond 2 decimal places
    "0.001",
    "123.4567",
])
def test_create_budget_more_than_two_decimals_rejected(user_a, sys_categories, decimal_str):
    """Amounts with more than two decimal places (including trailing zeros) are rejected."""
    budget, err = create_budget(
        user_id=user_a.id,
        category_id=sys_categories["groceries"].id,
        amount_raw=decimal_str,
        year=2026,
        month=11,
    )
    assert budget is None
    assert "more than two decimal places" in err


def test_create_budget_rejects_float(user_a, sys_categories):
    """Passing a Python float directly as the amount raises a rejection."""
    budget, err = create_budget(
        user_id=user_a.id,
        category_id=sys_categories["groceries"].id,
        amount_raw=150.00,  # float
        year=2026,
        month=11,
    )
    assert budget is None
    assert "Floating-point values are not permitted" in err


def test_create_budget_rejects_income_category(user_a, sys_categories):
    """Budgets can only be set for EXPENSE categories. INCOME categories are rejected."""
    budget, err = create_budget(
        user_id=user_a.id,
        category_id=sys_categories["salary"].id,  # INCOME category
        amount_raw="5000.00",
        year=2026,
        month=11,
    )
    assert budget is None
    assert "Budgets can only be set for EXPENSE categories" in err


def test_create_budget_nonexistent_and_foreign_category(user_a, user_b):
    """Nonexistent category IDs or private categories owned by another user are rejected."""
    # Nonexistent
    budget, err = create_budget(
        user_id=user_a.id,
        category_id=999999,
        amount_raw="100.00",
        year=2026,
        month=11,
    )
    assert budget is None
    assert "not found or not accessible" in err

    # User B's private custom category
    cat_b = Category(name="Bob Private Expense", type="EXPENSE", user_id=user_b.id)
    db.session.add(cat_b)
    db.session.commit()

    # User A attempting to budget Bob's category
    budget_b, err_b = create_budget(
        user_id=user_a.id,
        category_id=cat_b.id,
        amount_raw="100.00",
        year=2026,
        month=11,
    )
    assert budget_b is None
    assert "not found or not accessible" in err_b


@pytest.mark.parametrize("invalid_y, invalid_m, expected_err", [
    (2026, 0, "Month must be between 1 and 12"),
    (2026, 13, "Month must be between 1 and 12"),
    (1999, 11, "Year must be between 2000 and 2100"),
    (2150, 11, "Year must be between 2000 and 2100"),
    ("bad", 11, "Invalid month or year"),
    (2026, "bad", "Invalid month or year"),
])
def test_create_budget_invalid_period(user_a, sys_categories, invalid_y, invalid_m, expected_err):
    """Out-of-range months and years are rejected before database insert."""
    budget, err = create_budget(
        user_id=user_a.id,
        category_id=sys_categories["groceries"].id,
        amount_raw="100.00",
        year=invalid_y,
        month=invalid_m,
    )
    assert budget is None
    assert expected_err in err


def test_update_budget_amount(user_a, sys_categories):
    """User can update the allocation amount of their existing budget."""
    budget, _ = create_budget(user_a.id, sys_categories["groceries"].id, "300.00", 2026, 11)

    updated, err = update_budget(budget.id, user_a.id, "500.00")
    assert err is None
    assert updated.amount == Decimal("500.00")


def test_update_budget_category(user_a, sys_categories):
    """User can change the category of an existing budget if no conflict exists."""
    budget, _ = create_budget(user_a.id, sys_categories["groceries"].id, "300.00", 2026, 11)

    updated, err = update_budget(
        budget_id=budget.id,
        user_id=user_a.id,
        amount_raw="350.00",
        category_id=sys_categories["rent"].id,
    )
    assert err is None
    assert updated.category_id == sys_categories["rent"].id
    assert updated.amount == Decimal("350.00")


def test_update_budget_duplicate_conflict(user_a, sys_categories):
    """Updating a budget's category to one that already has a budget in that month returns a conflict error."""
    b1, _ = create_budget(user_a.id, sys_categories["groceries"].id, "300.00", 2026, 11)
    b2, _ = create_budget(user_a.id, sys_categories["rent"].id, "1200.00", 2026, 11)

    # Attempt to change b2's category to groceries (which b1 already owns)
    updated, err = update_budget(
        budget_id=b2.id,
        user_id=user_a.id,
        amount_raw="1200.00",
        category_id=sys_categories["groceries"].id,
    )
    assert updated is None
    assert "already exists" in err


def test_update_and_delete_budget_foreign_user_isolation(user_a, user_b, sys_categories):
    """User B cannot view, update, or delete User A's budget."""
    budget_a, _ = create_budget(user_a.id, sys_categories["groceries"].id, "300.00", 2026, 11)

    # Lookup
    assert get_budget_by_id(budget_a.id, user_b.id) is None
    assert get_budget_by_id(budget_a.id, user_a.id) is not None

    # Update attempt
    upd, err = update_budget(budget_a.id, user_b.id, "999.00")
    assert upd is None
    assert "Budget not found" in err

    # Delete attempt
    ok, err_del = delete_budget(budget_a.id, user_b.id)
    assert ok is False
    assert "Budget not found" in err_del

    # Ensure budget still exists untouched
    re_check = get_budget_by_id(budget_a.id, user_a.id)
    assert re_check is not None
    assert re_check.amount == Decimal("300.00")


def test_delete_budget_success(user_a, sys_categories):
    """Deleting a budget deletes the budget record without affecting categories or transactions."""
    budget, _ = create_budget(user_a.id, sys_categories["groceries"].id, "300.00", 2026, 11)
    tx, _ = create_transaction(user_a.id, "EXPENSE", "50.00", sys_categories["groceries"].id, "2026-11-05")

    ok, err = delete_budget(budget.id, user_a.id)
    assert ok is True
    assert err is None

    # Budget is deleted
    assert get_budget_by_id(budget.id, user_a.id) is None

    # Category and Transaction are preserved
    assert db.session.get(Category, sys_categories["groceries"].id) is not None
    assert db.session.get(Transaction, tx.id) is not None


# ---------------------------------------------------------------------------
# 3. Available Categories Dropdown Tests
# ---------------------------------------------------------------------------

def test_get_available_expense_categories_for_budget(user_a, sys_categories, user_category_a):
    """Available categories excludes categories already budgeted in the month and excludes INCOME."""
    # Initially: Groceries, Housing & Rent, Utilities, and Alice Hobbies are available. Salary (INCOME) is excluded.
    avail = get_available_expense_categories_for_budget(user_a.id, year=2026, month=11)
    avail_names = [c.name for c in avail]
    assert "Groceries" in avail_names
    assert "Housing & Rent" in avail_names
    assert "Utilities" in avail_names
    assert "Alice Hobbies" in avail_names
    assert "Salary" not in avail_names

    # Budget groceries in November 2026
    budget, _ = create_budget(user_a.id, sys_categories["groceries"].id, "300.00", 2026, 11)

    # Groceries should now be excluded from new budget creation
    avail_after = get_available_expense_categories_for_budget(user_a.id, year=2026, month=11)
    avail_after_names = [c.name for c in avail_after]
    assert "Groceries" not in avail_after_names

    # But Groceries in December 2026 is still available
    avail_dec = get_available_expense_categories_for_budget(user_a.id, year=2026, month=12)
    assert "Groceries" in [c.name for c in avail_dec]

    # When editing the existing budget, Groceries should be included in the list
    avail_editing = get_available_expense_categories_for_budget(
        user_a.id, year=2026, month=11, current_budget_id=budget.id
    )
    assert "Groceries" in [c.name for c in avail_editing]


# ---------------------------------------------------------------------------
# 4. Spending Calculations and Status Tests
# ---------------------------------------------------------------------------

def test_status_threshold_determination():
    """Unrounded ratio determines status: <80% NORMAL, 80%-<100% WARNING, 100% EXHAUSTED, >100% OVERSPENT."""
    alloc = Decimal("100.00")

    # Normal (< 80%)
    assert determine_budget_status(alloc, Decimal("0.00")) == STATUS_NORMAL
    assert determine_budget_status(alloc, Decimal("79.99")) == STATUS_NORMAL

    # Warning (80.0% to < 100.0%)
    assert determine_budget_status(alloc, Decimal("80.00")) == STATUS_WARNING
    assert determine_budget_status(alloc, Decimal("99.99")) == STATUS_WARNING

    # Exhausted (Exactly 100%)
    assert determine_budget_status(alloc, Decimal("100.00")) == STATUS_EXHAUSTED

    # Overspent (> 100%)
    assert determine_budget_status(alloc, Decimal("100.01")) == STATUS_OVERSPENT
    assert determine_budget_status(alloc, Decimal("150.00")) == STATUS_OVERSPENT


def test_get_monthly_budget_summary_no_transactions(user_a, sys_categories):
    """Budget with zero transactions reports 0 spending, full remaining balance, and NORMAL status."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)

    summary = get_monthly_budget_summary(user_a.id, year=2026, month=11)
    assert summary["has_budgets"] is True
    assert summary["budget_count"] == 1
    assert summary["total_allocated"] == Decimal("500.00")
    assert summary["total_spent"] == Decimal("0.00")
    assert summary["total_remaining"] == Decimal("500.00")
    assert summary["overall_utilization"] == Decimal("0.0")
    assert summary["normal_count"] == 1
    assert summary["warning_count"] == 0
    assert summary["exhausted_count"] == 0
    assert summary["overspent_count"] == 0

    item = summary["items"][0]
    assert item["allocated"] == Decimal("500.00")
    assert item["spent"] == Decimal("0.00")
    assert item["remaining"] == Decimal("500.00")
    assert item["utilization_rate"] == Decimal("0.0")
    assert item["status"] == STATUS_NORMAL
    assert item["transaction_count"] == 0


def test_get_monthly_budget_summary_partial_spending_normal(user_a, sys_categories):
    """Spending below 80% reports NORMAL status and accurate remaining balance."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "250.00", sys_categories["groceries"].id, "2026-11-10")

    summary = get_monthly_budget_summary(user_a.id, year=2026, month=11)
    assert summary["total_spent"] == Decimal("250.00")
    assert summary["total_remaining"] == Decimal("250.00")
    assert summary["overall_utilization"] == Decimal("50.0")

    item = summary["items"][0]
    assert item["spent"] == Decimal("250.00")
    assert item["remaining"] == Decimal("250.00")
    assert item["utilization_rate"] == Decimal("50.0")
    assert item["status"] == STATUS_NORMAL
    assert item["transaction_count"] == 1


def test_get_monthly_budget_summary_exact_80_percent_warning(user_a, sys_categories):
    """Spending exactly 80.0% of allocation triggers WARNING status."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "400.00", sys_categories["groceries"].id, "2026-11-15")

    summary = get_monthly_budget_summary(user_a.id, year=2026, month=11)
    item = summary["items"][0]
    assert item["spent"] == Decimal("400.00")
    assert item["remaining"] == Decimal("100.00")
    assert item["utilization_rate"] == Decimal("80.0")
    assert item["status"] == STATUS_WARNING
    assert summary["warning_count"] == 1


def test_get_monthly_budget_summary_exact_100_percent_exhausted(user_a, sys_categories):
    """Spending exactly 100.0% of allocation triggers EXHAUSTED status with $0.00 remaining."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "500.00", sys_categories["groceries"].id, "2026-11-20")

    summary = get_monthly_budget_summary(user_a.id, year=2026, month=11)
    item = summary["items"][0]
    assert item["spent"] == Decimal("500.00")
    assert item["remaining"] == Decimal("0.00")
    assert item["utilization_rate"] == Decimal("100.0")
    assert item["status"] == STATUS_EXHAUSTED
    assert summary["exhausted_count"] == 1


def test_get_monthly_budget_summary_overspent(user_a, sys_categories):
    """Spending exceeding allocation produces negative remaining balance and OVERSPENT status."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "650.00", sys_categories["groceries"].id, "2026-11-25")

    summary = get_monthly_budget_summary(user_a.id, year=2026, month=11)
    item = summary["items"][0]
    assert item["spent"] == Decimal("650.00")
    assert item["remaining"] == Decimal("-150.00")
    assert item["utilization_rate"] == Decimal("130.0")
    assert item["status"] == STATUS_OVERSPENT
    assert summary["overspent_count"] == 1


def test_get_monthly_budget_summary_multiple_categories(user_a, sys_categories):
    """Multi-category summary aggregates totals and counts across different statuses accurately."""
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 11)  # Will spend $100 -> NORMAL
    create_budget(user_a.id, sys_categories["rent"].id, "1000.00", 2026, 11)     # Will spend $850 -> WARNING
    create_budget(user_a.id, sys_categories["utilities"].id, "200.00", 2026, 11) # Will spend $250 -> OVERSPENT

    create_transaction(user_a.id, "EXPENSE", "100.00", sys_categories["groceries"].id, "2026-11-05")
    create_transaction(user_a.id, "EXPENSE", "850.00", sys_categories["rent"].id, "2026-11-01")
    create_transaction(user_a.id, "EXPENSE", "250.00", sys_categories["utilities"].id, "2026-11-12")

    summary = get_monthly_budget_summary(user_a.id, year=2026, month=11)
    assert summary["budget_count"] == 3
    assert summary["total_allocated"] == Decimal("1600.00")
    assert summary["total_spent"] == Decimal("1200.00")
    assert summary["total_remaining"] == Decimal("400.00")
    assert summary["overall_utilization"] == Decimal("75.0")
    assert summary["normal_count"] == 1
    assert summary["warning_count"] == 1
    assert summary["exhausted_count"] == 0
    assert summary["overspent_count"] == 1


def test_get_monthly_budget_summary_excludes_income_transactions(user_a, sys_categories):
    """INCOME transactions are never included in budget spending calculations."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)

    # An expense transaction
    create_transaction(user_a.id, "EXPENSE", "100.00", sys_categories["groceries"].id, "2026-11-05")
    # A salary income transaction
    create_transaction(user_a.id, "INCOME", "5000.00", sys_categories["salary"].id, "2026-11-01")

    summary = get_monthly_budget_summary(user_a.id, year=2026, month=11)
    assert summary["total_spent"] == Decimal("100.00")


def test_get_monthly_budget_summary_tenant_isolation(user_a, user_b, sys_categories):
    """User B's transactions in the same category and month never affect User A's budget."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)
    create_budget(user_b.id, sys_categories["groceries"].id, "800.00", 2026, 11)

    # User B spends $700
    create_transaction(user_b.id, "EXPENSE", "700.00", sys_categories["groceries"].id, "2026-11-10")

    # User A has 0 spending
    summary_a = get_monthly_budget_summary(user_a.id, year=2026, month=11)
    assert summary_a["total_spent"] == Decimal("0.00")
    assert summary_a["items"][0]["spent"] == Decimal("0.00")

    # User B has $700 spending
    summary_b = get_monthly_budget_summary(user_b.id, year=2026, month=11)
    assert summary_b["total_spent"] == Decimal("700.00")


def test_get_monthly_budget_summary_date_boundaries(user_a, sys_categories):
    """Transactions on October 31 and December 1 are strictly excluded from November's budget."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)

    # Out of range: October 31
    create_transaction(user_a.id, "EXPENSE", "50.00", sys_categories["groceries"].id, "2026-10-31")
    # In range: November 1 and November 30
    create_transaction(user_a.id, "EXPENSE", "100.00", sys_categories["groceries"].id, "2026-11-01")
    create_transaction(user_a.id, "EXPENSE", "100.00", sys_categories["groceries"].id, "2026-11-30")
    # Out of range: December 1
    create_transaction(user_a.id, "EXPENSE", "75.00", sys_categories["groceries"].id, "2026-12-01")

    summary = get_monthly_budget_summary(user_a.id, year=2026, month=11)
    assert summary["total_spent"] == Decimal("200.00")
    assert summary["items"][0]["transaction_count"] == 2


def test_get_monthly_budget_summary_dynamic_recalculation(user_a, sys_categories):
    """Creating, editing, or deleting an expense transaction dynamically recalculates budget spending."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)

    # 1. Initially 0 spending
    s1 = get_monthly_budget_summary(user_a.id, 2026, 11)
    assert s1["total_spent"] == Decimal("0.00")

    # 2. Add transaction -> spending becomes $150
    tx, _ = create_transaction(user_a.id, "EXPENSE", "150.00", sys_categories["groceries"].id, "2026-11-05")
    s2 = get_monthly_budget_summary(user_a.id, 2026, 11)
    assert s2["total_spent"] == Decimal("150.00")

    # 3. Edit transaction amount -> spending becomes $300
    update_transaction(tx.id, user_a.id, "EXPENSE", "300.00", sys_categories["groceries"].id, "2026-11-05")
    s3 = get_monthly_budget_summary(user_a.id, 2026, 11)
    assert s3["total_spent"] == Decimal("300.00")

    # 4. Edit transaction date to October -> spending in November becomes $0
    update_transaction(tx.id, user_a.id, "EXPENSE", "300.00", sys_categories["groceries"].id, "2026-10-25")
    s4 = get_monthly_budget_summary(user_a.id, 2026, 11)
    assert s4["total_spent"] == Decimal("0.00")

    # 5. Move it back to November and delete it -> spending returns to $0
    update_transaction(tx.id, user_a.id, "EXPENSE", "300.00", sys_categories["groceries"].id, "2026-11-15")
    assert get_monthly_budget_summary(user_a.id, 2026, 11)["total_spent"] == Decimal("300.00")
    delete_transaction(tx.id, user_a.id)
    assert get_monthly_budget_summary(user_a.id, 2026, 11)["total_spent"] == Decimal("0.00")


# ---------------------------------------------------------------------------
# 5. Copy Previous Month Tests
# ---------------------------------------------------------------------------

def test_copy_previous_month_budgets_normal_transition(user_a, sys_categories):
    """Copies all budget allocations from October into November."""
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 10)
    create_budget(user_a.id, sys_categories["rent"].id, "1200.00", 2026, 10)

    count, err = copy_previous_month_budgets(user_a.id, target_year=2026, target_month=11)
    assert err is None
    assert count == 2

    nov_summary = get_monthly_budget_summary(user_a.id, 2026, 11)
    assert nov_summary["budget_count"] == 2
    assert nov_summary["total_allocated"] == Decimal("1600.00")


def test_copy_previous_month_budgets_december_to_january(user_a, sys_categories):
    """Copies budget allocations across year boundaries (December 2026 to January 2027)."""
    create_budget(user_a.id, sys_categories["groceries"].id, "450.00", 2026, 12)
    create_budget(user_a.id, sys_categories["utilities"].id, "180.00", 2026, 12)

    count, err = copy_previous_month_budgets(user_a.id, target_year=2027, target_month=1)
    assert err is None
    assert count == 2

    jan_summary = get_monthly_budget_summary(user_a.id, 2027, 1)
    assert jan_summary["budget_count"] == 2
    assert jan_summary["total_allocated"] == Decimal("630.00")


def test_copy_previous_month_budgets_skips_existing_target_allocations(user_a, sys_categories):
    """Skips categories that already have a budget in target month and never overwrites them."""
    # October has Groceries ($400) and Rent ($1200)
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 10)
    create_budget(user_a.id, sys_categories["rent"].id, "1200.00", 2026, 10)

    # November already has Groceries pre-set to $500
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)

    # Copy from October into November -> only Rent should be copied
    count, err = copy_previous_month_budgets(user_a.id, target_year=2026, target_month=11)
    assert err is None
    assert count == 1  # Only Rent copied

    nov_summary = get_monthly_budget_summary(user_a.id, 2026, 11)
    assert nov_summary["budget_count"] == 2
    # Groceries allocation remains $500 (not overwritten by October's $400)
    g_item = next(i for i in nov_summary["items"] if i["category"].name == "Groceries")
    assert g_item["allocated"] == Decimal("500.00")
    r_item = next(i for i in nov_summary["items"] if i["category"].name == "Housing & Rent")
    assert r_item["allocated"] == Decimal("1200.00")


def test_copy_previous_month_budgets_all_already_exist(user_a, sys_categories):
    """When all previous month categories already exist in target month, returns 0 and message."""
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 10)
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)

    count, msg = copy_previous_month_budgets(user_a.id, target_year=2026, target_month=11)
    assert count == 0
    assert "already have budgets" in msg


def test_copy_previous_month_budgets_no_source_budgets(user_a):
    """When previous month has zero budgets, returns 0 and informative message."""
    count, msg = copy_previous_month_budgets(user_a.id, target_year=2026, target_month=11)
    assert count == 0
    assert "No budgets found in October 2026" in msg


def test_copy_previous_month_budgets_invalid_period(user_a):
    """Invalid month or year values for copy operation return 0 with error message."""
    c1, err1 = copy_previous_month_budgets(user_a.id, target_year=2026, target_month=13)
    assert c1 == 0
    assert "Invalid target month" in err1

    c2, err2 = copy_previous_month_budgets(user_a.id, target_year=1999, target_month=11)
    assert c2 == 0
    assert "Invalid target year" in err2


def test_copy_previous_month_budgets_rollback_on_database_error(user_a, sys_categories):
    """Database exception triggers session rollback without committing partial records."""
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 10)

    with patch("app.services.budget_service.db.session.commit", side_effect=SQLAlchemyError("DB Error")):
        count, err = copy_previous_month_budgets(user_a.id, target_year=2026, target_month=11)
        assert count == 0
        assert "Failed to copy budgets" in err

    # Ensure no orphan target budget was committed
    assert get_monthly_budget_summary(user_a.id, 2026, 11)["budget_count"] == 0
