"""
Unit tests for Stage 1: Transaction Service Layer (app/services/transaction_service.py).

Verifies:
  - Monetary precision (strictly <= 2 decimal places, no floats, no NaN/Infinity)
  - Date parsing and date range boundaries
  - Inaccessible category filtering (returns zero results)
  - Category access and type consistency on create and update
  - Ownership preservation and multi-tenant scoping
  - Pagination defaults and maximum clamping
  - Database error handling and rollback with subsequent operation verification
"""
from datetime import date
from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError
from unittest.mock import patch

from app.models.category import Category
from app.models.transaction import Transaction
from app.models.user import User
from app.services.transaction_service import (
    DEFAULT_PER_PAGE,
    MAX_PER_PAGE,
    create_transaction,
    delete_transaction,
    get_accessible_categories,
    get_accessible_category,
    get_user_transactions,
    parse_and_validate_amount,
    parse_and_validate_date,
    update_transaction,
    validate_date_range,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def user_one(db):
    user = User(username="user_one", email="one@example.com")
    user.set_password("Password123")
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def user_two(db):
    user = User(username="user_two", email="two@example.com")
    user.set_password("Password123")
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def sys_income_cat(db):
    cat = Category(name="Salary", type="INCOME", user_id=None)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def sys_expense_cat(db):
    cat = Category(name="Groceries", type="EXPENSE", user_id=None)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def user_one_cat(db, user_one):
    cat = Category(name="Freelance", type="INCOME", user_id=user_one.id)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def user_two_cat(db, user_two):
    cat = Category(name="Secret Expense", type="EXPENSE", user_id=user_two.id)
    db.session.add(cat)
    db.session.commit()
    return cat


# ---------------------------------------------------------------------------
# 1. Monetary Precision Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("valid_input,expected", [
    ("10.50", Decimal("10.50")),
    ("10.5", Decimal("10.5")),
    ("10", Decimal("10")),
    ("0.01", Decimal("0.01")),
    ("999999.99", Decimal("999999.99")),
    (Decimal("10.50"), Decimal("10.50")),
    (100, Decimal("100")),
])
def test_parse_and_validate_amount_valid(valid_input, expected):
    """Valid amounts parse correctly into Decimal with precision preserved."""
    assert parse_and_validate_amount(valid_input) == expected


def test_parse_and_validate_amount_rejects_floats():
    """Floats must be strictly prohibited to prevent financial rounding drift."""
    with pytest.raises(ValueError, match="Floating-point values are not permitted"):
        parse_and_validate_amount(10.50)


@pytest.mark.parametrize("invalid_decimal_places", [
    "10.505",
    "10.500",  # Trailing zero beyond 2 decimal places must be rejected
    "0.001",
    "1.000",
    "123.4567",
    Decimal("10.123"),
    Decimal("10.500"),
])
def test_parse_and_validate_amount_rejects_excess_decimal_places(invalid_decimal_places):
    """Representations with more than two decimal places must be rejected."""
    with pytest.raises(ValueError, match="cannot have more than two decimal places"):
        parse_and_validate_amount(invalid_decimal_places)


@pytest.mark.parametrize("non_positive", [
    "0",
    "0.00",
    "-0.01",
    "-10.50",
    Decimal("0"),
    Decimal("-5"),
])
def test_parse_and_validate_amount_rejects_non_positive(non_positive):
    """Amounts <= 0 must be rejected."""
    with pytest.raises(ValueError, match="strictly greater than zero"):
        parse_and_validate_amount(non_positive)


@pytest.mark.parametrize("malformed", [
    "abc",
    "",
    "   ",
    None,
    "NaN",
    "Infinity",
    "-Infinity",
    Decimal("NaN"),
    Decimal("Infinity"),
])
def test_parse_and_validate_amount_rejects_malformed_and_nan(malformed):
    """Malformed strings, NaN, and Infinity must be rejected."""
    with pytest.raises(ValueError):
        parse_and_validate_amount(malformed)


# ---------------------------------------------------------------------------
# 2. Date Validation & Range Tests
# ---------------------------------------------------------------------------

def test_parse_and_validate_date_valid():
    """Parses valid ISO date strings and date instances."""
    parsed = parse_and_validate_date("2026-11-17")
    assert parsed == date(2026, 11, 17)
    assert parse_and_validate_date(date(2026, 11, 17)) == date(2026, 11, 17)


@pytest.mark.parametrize("invalid_date", [
    "2026-02-31",
    "17-11-2026",
    "not-a-date",
    "",
    None,
])
def test_parse_and_validate_date_invalid(invalid_date):
    """Malformed or invalid dates raise ValueError."""
    with pytest.raises(ValueError):
        parse_and_validate_date(invalid_date)


def test_validate_date_range():
    """Validates start_date <= end_date."""
    # Valid
    validate_date_range(date(2026, 11, 1), date(2026, 11, 17))
    validate_date_range(date(2026, 11, 17), date(2026, 11, 17))
    validate_date_range(None, date(2026, 11, 17))
    validate_date_range(date(2026, 11, 1), None)

    # Invalid
    with pytest.raises(ValueError, match="Start date cannot be after end date"):
        validate_date_range(date(2026, 11, 18), date(2026, 11, 17))


# ---------------------------------------------------------------------------
# 3. Category Access & Privacy Tests
# ---------------------------------------------------------------------------

def test_get_accessible_category(user_one, user_two, sys_income_cat, user_one_cat, user_two_cat):
    """User can access system categories and own categories, but not foreign categories."""
    assert get_accessible_category(sys_income_cat.id, user_one.id) is not None
    assert get_accessible_category(user_one_cat.id, user_one.id) is not None

    # User One cannot access User Two's private category
    assert get_accessible_category(user_two_cat.id, user_one.id) is None


def test_get_accessible_categories_filtering(user_one, sys_income_cat, sys_expense_cat, user_one_cat):
    """Returns accessible categories filtered by type."""
    income_cats = get_accessible_categories(user_one.id, "INCOME")
    assert all(c.type == "INCOME" for c in income_cats)
    assert any(c.name == "Salary" for c in income_cats)
    assert any(c.name == "Freelance" for c in income_cats)

    expense_cats = get_accessible_categories(user_one.id, "EXPENSE")
    assert all(c.type == "EXPENSE" for c in expense_cats)
    assert any(c.name == "Groceries" for c in expense_cats)


# ---------------------------------------------------------------------------
# 4. CRUD Operations & Consistency Tests
# ---------------------------------------------------------------------------

def test_create_transaction_success(user_one, sys_expense_cat):
    """Successfully creates a transaction and persists to database."""
    tx, err = create_transaction(
        user_id=user_one.id,
        transaction_type="EXPENSE",
        amount_raw="45.50",
        category_id=sys_expense_cat.id,
        transaction_date_raw="2026-11-17",
        description="Weekly grocery trip",
    )
    assert err is None
    assert tx is not None
    assert tx.id is not None
    assert tx.amount == Decimal("45.50")
    assert tx.type == "EXPENSE"
    assert tx.user_id == user_one.id
    assert tx.category_id == sys_expense_cat.id


def test_create_transaction_type_mismatch_fails(user_one, sys_expense_cat):
    """INCOME transaction cannot be assigned to an EXPENSE category."""
    tx, err = create_transaction(
        user_id=user_one.id,
        transaction_type="INCOME",
        amount_raw="50.00",
        category_id=sys_expense_cat.id,
        transaction_date_raw="2026-11-17",
    )
    assert tx is None
    assert "does not match category type" in err


def test_create_transaction_inaccessible_category_fails(user_one, user_two_cat):
    """Cannot assign transaction to another user's private category."""
    tx, err = create_transaction(
        user_id=user_one.id,
        transaction_type="EXPENSE",
        amount_raw="50.00",
        category_id=user_two_cat.id,
        transaction_date_raw="2026-11-17",
    )
    assert tx is None
    assert "Selected category is invalid or not accessible." == err


def test_update_transaction_success(user_one, sys_expense_cat):
    """Updates an existing transaction while preserving ownership."""
    tx, _ = create_transaction(
        user_id=user_one.id,
        transaction_type="EXPENSE",
        amount_raw="20.00",
        category_id=sys_expense_cat.id,
        transaction_date_raw="2026-11-17",
    )

    updated_tx, err = update_transaction(
        transaction_id=tx.id,
        user_id=user_one.id,
        transaction_type="EXPENSE",
        amount_raw="25.50",
        category_id=sys_expense_cat.id,
        transaction_date_raw="2026-11-18",
        description="Updated notes",
    )
    assert err is None
    assert updated_tx.amount == Decimal("25.50")
    assert updated_tx.transaction_date == date(2026, 11, 18)
    assert updated_tx.description == "Updated notes"
    assert updated_tx.user_id == user_one.id  # Ownership strictly preserved


def test_update_foreign_transaction_fails(user_one, user_two, sys_expense_cat):
    """User Two cannot update User One's transaction (returns 'Transaction not found.')."""
    tx, _ = create_transaction(
        user_id=user_one.id,
        transaction_type="EXPENSE",
        amount_raw="20.00",
        category_id=sys_expense_cat.id,
        transaction_date_raw="2026-11-17",
    )

    updated_tx, err = update_transaction(
        transaction_id=tx.id,
        user_id=user_two.id,  # Unauthorized user
        transaction_type="EXPENSE",
        amount_raw="30.00",
        category_id=sys_expense_cat.id,
        transaction_date_raw="2026-11-17",
    )
    assert updated_tx is None
    assert err == "Transaction not found."


def test_delete_transaction_success(db, user_one, sys_expense_cat):
    """Deletes transaction and verifies category remains untouched."""
    tx, _ = create_transaction(
        user_id=user_one.id,
        transaction_type="EXPENSE",
        amount_raw="15.00",
        category_id=sys_expense_cat.id,
        transaction_date_raw="2026-11-17",
    )
    tx_id = tx.id
    cat_id = sys_expense_cat.id

    success, err = delete_transaction(tx_id, user_one.id)
    assert success is True
    assert err is None
    assert db.session.get(Transaction, tx_id) is None
    # Category must not be deleted
    assert db.session.get(Category, cat_id) is not None


def test_delete_foreign_transaction_fails(user_one, user_two, sys_expense_cat):
    """User Two cannot delete User One's transaction."""
    tx, _ = create_transaction(
        user_id=user_one.id,
        transaction_type="EXPENSE",
        amount_raw="15.00",
        category_id=sys_expense_cat.id,
        transaction_date_raw="2026-11-17",
    )

    success, err = delete_transaction(tx.id, user_two.id)
    assert success is False
    assert err == "Transaction not found."


# ---------------------------------------------------------------------------
# 5. Filtering & Pagination Tests
# ---------------------------------------------------------------------------

def test_get_user_transactions_filtering_and_boundaries(user_one, sys_income_cat, sys_expense_cat):
    """Tests type, date range boundaries (inclusive), and category filtering."""
    create_transaction(user_one.id, "EXPENSE", "10.00", sys_expense_cat.id, "2026-11-10")
    create_transaction(user_one.id, "EXPENSE", "20.00", sys_expense_cat.id, "2026-11-15")
    create_transaction(user_one.id, "INCOME", "500.00", sys_income_cat.id, "2026-11-15")
    create_transaction(user_one.id, "EXPENSE", "30.00", sys_expense_cat.id, "2026-11-20")

    # Filter by type
    income_page = get_user_transactions(user_one.id, transaction_type="INCOME")
    assert income_page.total == 1
    assert income_page.items[0].amount == Decimal("500.00")

    # Filter by date range (inclusive boundaries 2026-11-10 to 2026-11-15)
    range_page = get_user_transactions(
        user_one.id,
        start_date="2026-11-10",
        end_date="2026-11-15",
    )
    assert range_page.total == 3

    # Filter by category
    cat_page = get_user_transactions(user_one.id, category_id=sys_income_cat.id)
    assert cat_page.total == 1


def test_get_user_transactions_inaccessible_category_returns_zero_results(user_one, user_two_cat):
    """When an inaccessible category_id is supplied, return zero results rather than ignoring."""
    # User Two's category supplied to User One's query
    page = get_user_transactions(user_one.id, category_id=user_two_cat.id)
    assert page.total == 0
    assert len(page.items) == 0


def test_get_user_transactions_pagination_clamping(user_one, sys_expense_cat):
    """Enforces default page size and maximum clamping."""
    for i in range(20):
        create_transaction(user_one.id, "EXPENSE", "5.00", sys_expense_cat.id, "2026-11-17")

    # Default per_page is 15
    default_page = get_user_transactions(user_one.id, page=1)
    assert len(default_page.items) == DEFAULT_PER_PAGE
    assert default_page.total == 20

    # Max clamp to 50
    clamped_page = get_user_transactions(user_one.id, per_page=1000)
    assert clamped_page.per_page == MAX_PER_PAGE

    # Malformed page number safely defaults to 1
    safe_page = get_user_transactions(user_one.id, page="invalid")
    assert safe_page.page == 1


# ---------------------------------------------------------------------------
# 6. Database Rollback & Subsequent Operations Tests (Decision 5)
# ---------------------------------------------------------------------------

def test_create_transaction_rollback_and_subsequent_valid_operation(db, user_one, sys_expense_cat):
    """
    Verifies that a database failure triggers a rollback, leaves no lingering
    uncommitted records, and allows subsequent database operations to succeed cleanly.
    """
    initial_count = Transaction.query.filter_by(user_id=user_one.id).count()

    # 1. Simulate a failed write via patched db.session.commit raising IntegrityError
    with patch.object(db.session, "commit", side_effect=IntegrityError("mock statement", {}, None)):
        tx, err = create_transaction(
            user_id=user_one.id,
            transaction_type="EXPENSE",
            amount_raw="99.99",
            category_id=sys_expense_cat.id,
            transaction_date_raw="2026-11-17",
            description="Failed transaction",
        )
        assert tx is None
        assert "Invalid transaction data or database constraint violation." == err

    # 2. Verify failed write was rolled back and was NOT persisted
    assert Transaction.query.filter_by(user_id=user_one.id).count() == initial_count
    assert Transaction.query.filter_by(description="Failed transaction").first() is None

    # 3. Verify subsequent valid database operation on the same session succeeds cleanly
    valid_tx, valid_err = create_transaction(
        user_id=user_one.id,
        transaction_type="EXPENSE",
        amount_raw="50.00",
        category_id=sys_expense_cat.id,
        transaction_date_raw="2026-11-17",
        description="Subsequent valid transaction",
    )
    assert valid_err is None
    assert valid_tx is not None
    assert valid_tx.id is not None
    assert Transaction.query.filter_by(user_id=user_one.id).count() == initial_count + 1
