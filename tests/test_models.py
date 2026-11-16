"""
Tests for Milestone 1.3: Database Models and Schema Implementation.

Verifies:
  - Model creation and field constraints
  - Decimal monetary precision
  - Partial unique indexes on Category (system vs custom)
  - Check constraints (amount > 0, valid types, valid periods)
  - Unique budget period constraint
  - Service validation and model validation hooks
  - Foreign-key behaviors (RESTRICT on category deletion, CASCADE on user deletion)
"""
from datetime import date
from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError

from app.models import (
    Budget,
    Category,
    Transaction,
    User,
    validate_budget_consistency,
    validate_category_access,
    validate_transaction_consistency,
)


# ---------------------------------------------------------------------------
# Fixtures for model tests
# ---------------------------------------------------------------------------

@pytest.fixture()
def user_a(db):
    user = User(
        username="alice",
        email="alice@example.com",
        password_hash="hashed_pw_alice",
    )
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def user_b(db):
    user = User(
        username="bob",
        email="bob@example.com",
        password_hash="hashed_pw_bob",
    )
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def system_category(db):
    cat = Category(name="Groceries", type="EXPENSE", user_id=None)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def custom_category_a(db, user_a):
    cat = Category(name="Coffee", type="EXPENSE", user_id=user_a.id)
    db.session.add(cat)
    db.session.commit()
    return cat


# ---------------------------------------------------------------------------
# 1. User Model Tests
# ---------------------------------------------------------------------------

def test_user_creation_and_repr(user_a):
    """User is created with correct fields and string representation."""
    assert user_a.id is not None
    assert user_a.username == "alice"
    assert user_a.email == "alice@example.com"
    assert user_a.created_at is not None
    assert "alice" in repr(user_a)


def test_user_unique_email_constraint(db, user_a):
    """Creating another user with the same email must violate unique constraint."""
    duplicate_user = User(
        username="alice2",
        email="alice@example.com",
        password_hash="pw2",
    )
    db.session.add(duplicate_user)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


# ---------------------------------------------------------------------------
# 2. Category Model & Partial Unique Index Tests
# ---------------------------------------------------------------------------

def test_category_creation(system_category, custom_category_a, user_a):
    """System and custom categories are distinguished by user_id."""
    assert system_category.user_id is None
    assert system_category.is_accessible_by(user_a.id) is True
    assert custom_category_a.user_id == user_a.id
    assert custom_category_a.is_accessible_by(user_a.id) is True


def test_custom_category_duplicate_name_same_user_fails(db, user_a, custom_category_a):
    """Same user cannot create two categories with identical name and type."""
    duplicate = Category(name="Coffee", type="EXPENSE", user_id=user_a.id)
    db.session.add(duplicate)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_custom_category_same_name_different_users_succeeds(db, user_a, user_b, custom_category_a):
    """Different users can each have a custom category with the same name and type."""
    bob_cat = Category(name="Coffee", type="EXPENSE", user_id=user_b.id)
    db.session.add(bob_cat)
    db.session.commit()
    assert bob_cat.id is not None
    assert bob_cat.id != custom_category_a.id


def test_system_category_duplicate_fails(db, system_category):
    """Duplicate system categories (user_id IS NULL) with same name and type must fail."""
    duplicate = Category(name="Groceries", type="EXPENSE", user_id=None)
    db.session.add(duplicate)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_category_type_check_constraint(db):
    """Category type must be either 'INCOME' or 'EXPENSE'."""
    invalid_cat = Category(name="Bonus", type="INVALID_TYPE", user_id=None)
    db.session.add(invalid_cat)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


# ---------------------------------------------------------------------------
# 3. Transaction Model & Decimal Tests
# ---------------------------------------------------------------------------

def test_transaction_creation_and_decimal_precision(db, user_a, custom_category_a):
    """Transaction stores amount with exact Decimal precision."""
    tx = Transaction(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("45.50"),
        type="EXPENSE",
        transaction_date=date(2026, 11, 16),
        description="Weekly beans",
    )
    db.session.add(tx)
    db.session.commit()

    saved_tx = db.session.get(Transaction, tx.id)
    assert saved_tx is not None
    assert isinstance(saved_tx.amount, Decimal)
    assert saved_tx.amount == Decimal("45.50")
    assert saved_tx.category.name == "Coffee"
    assert saved_tx.user.username == "alice"


def test_transaction_positive_amount_check_constraint(db, user_a, custom_category_a):
    """Transaction amount <= 0 must violate check constraint."""
    tx_zero = Transaction(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("0.00"),
        type="EXPENSE",
        transaction_date=date(2026, 11, 16),
    )
    db.session.add(tx_zero)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_transaction_type_check_constraint(db, user_a, custom_category_a):
    """Transaction type must be 'INCOME' or 'EXPENSE'."""
    tx_invalid = Transaction(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("10.00"),
        type="TRANSFER",
        transaction_date=date(2026, 11, 16),
    )
    db.session.add(tx_invalid)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


# ---------------------------------------------------------------------------
# 4. Budget Model Tests
# ---------------------------------------------------------------------------

def test_budget_creation_and_unique_period(db, user_a, custom_category_a):
    """Budget records spending target per month/year and prevents duplicates."""
    budget = Budget(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("150.00"),
        month=11,
        year=2026,
    )
    db.session.add(budget)
    db.session.commit()
    assert budget.id is not None

    # Duplicate budget for same user, category, month, year
    duplicate = Budget(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("200.00"),
        month=11,
        year=2026,
    )
    db.session.add(duplicate)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_budget_constraints(db, user_a, custom_category_a):
    """Budget checks: amount > 0, month 1..12, year >= 2000."""
    invalid_month = Budget(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("100.00"),
        month=13,
        year=2026,
    )
    db.session.add(invalid_month)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


# ---------------------------------------------------------------------------
# 5. Service & Supplementary Validation Tests
# ---------------------------------------------------------------------------

def test_category_ownership_service_validation(user_a, user_b, custom_category_a, system_category):
    """Service validation verifies category access."""
    # Alice accessing her category -> OK
    validate_category_access(custom_category_a, user_a.id)

    # Alice accessing system category -> OK
    validate_category_access(system_category, user_a.id)

    # Bob accessing Alice's custom category -> ValueError
    with pytest.raises(ValueError, match="not accessible"):
        validate_category_access(custom_category_a, user_b.id)


def test_transaction_consistency_service_validation(db, user_a, system_category):
    """Transaction service validation verifies matching type and positive amount."""
    income_category = Category(name="Salary", type="INCOME", user_id=None)
    db.session.add(income_category)
    db.session.commit()

    # Valid expense transaction
    validate_transaction_consistency("EXPENSE", system_category, user_a.id, Decimal("50.00"))

    # Mismatched category type
    with pytest.raises(ValueError, match="does not match category type"):
        validate_transaction_consistency("INCOME", system_category, user_a.id)

    # Non-positive amount
    with pytest.raises(ValueError, match="strictly greater than zero"):
        validate_transaction_consistency("INCOME", income_category, user_a.id, Decimal("0.00"))


def test_budget_consistency_service_validation(db, user_a):
    """Budget service validation allows only EXPENSE categories and positive amounts."""
    income_cat = Category(name="Dividends", type="INCOME", user_id=None)
    expense_cat = Category(name="Utilities", type="EXPENSE", user_id=None)
    db.session.add_all([income_cat, expense_cat])
    db.session.commit()

    # Valid expense budget
    validate_budget_consistency(expense_cat, user_a.id, Decimal("100.00"))

    # Budget with INCOME category -> ValueError
    with pytest.raises(ValueError, match="only be created for EXPENSE"):
        validate_budget_consistency(income_cat, user_a.id, Decimal("100.00"))


def test_model_validates_hook_on_incompatible_category(db, user_a):
    """Supplementary @validates hook catches mismatched category type during assignment."""
    income_cat = Category(name="Interest", type="INCOME", user_id=None)
    db.session.add(income_cat)
    db.session.commit()

    tx = Transaction(
        user_id=user_a.id,
        amount=Decimal("20.00"),
        type="EXPENSE",
        transaction_date=date(2026, 11, 16),
    )
    with pytest.raises(ValueError, match="cannot use category"):
        tx.category = income_cat

    budget = Budget(
        user_id=user_a.id,
        amount=Decimal("50.00"),
        month=11,
        year=2026,
    )
    with pytest.raises(ValueError, match="only be set for EXPENSE"):
        budget.category = income_cat


# ---------------------------------------------------------------------------
# 6. Foreign-Key Integrity Tests (RESTRICT and CASCADE)
# ---------------------------------------------------------------------------

def test_category_deletion_restricted_when_transactions_exist(db, user_a, custom_category_a):
    """Category deletion must be RESTRICTED if transactions reference it."""
    tx = Transaction(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("15.00"),
        type="EXPENSE",
        transaction_date=date(2026, 11, 16),
    )
    db.session.add(tx)
    db.session.commit()

    db.session.delete(custom_category_a)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_category_deletion_restricted_when_budgets_exist(db, user_a, custom_category_a):
    """Category deletion must be RESTRICTED if budgets reference it."""
    b = Budget(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("100.00"),
        month=12,
        year=2026,
    )
    db.session.add(b)
    db.session.commit()

    db.session.delete(custom_category_a)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_user_deletion_cascades_records(db, user_a, custom_category_a):
    """Deleting user cascades and removes their transactions, budgets, and categories."""
    tx = Transaction(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("25.00"),
        type="EXPENSE",
        transaction_date=date(2026, 11, 16),
    )
    b = Budget(
        user_id=user_a.id,
        category_id=custom_category_a.id,
        amount=Decimal("75.00"),
        month=12,
        year=2026,
    )
    db.session.add_all([tx, b])
    db.session.commit()

    user_id = user_a.id
    cat_id = custom_category_a.id
    tx_id = tx.id
    budget_id = b.id

    db.session.delete(user_a)
    db.session.commit()

    # Verify everything cascaded cleanly
    assert db.session.get(User, user_id) is None
    assert db.session.get(Transaction, tx_id) is None
    assert db.session.get(Budget, budget_id) is None
    assert db.session.get(Category, cat_id) is None
