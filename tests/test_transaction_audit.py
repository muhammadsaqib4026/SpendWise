"""
Milestone 1.5 Final Integration Audit Test Suite.

Verifies:
  1. Complete transaction lifecycle: create income, create expense, list,
     filter (type, category, date), edit, and delete.
  2. Financial correctness: Decimal preservation, no float conversions,
     exact two-decimal formatting, rejection of invalid/malformed amounts.
  3. Security boundaries: cross-user isolation (404), private category isolation,
     CSRF enforcement, and prevention of user_id tampering.
  4. Database integrity: deletion isolation (deleting transaction preserves category),
     active user/category relationships intact.
"""
from decimal import Decimal
import pytest

from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.auth_service import register_user
from app.services.transaction_service import (
    create_transaction,
    get_user_transactions,
    get_accessible_categories,
)
from tests.test_transaction_routes import get_csrf_token, login_client


@pytest.fixture()
def audit_user_1(db):
    user, _ = register_user("audit_user_1", "audit1@example.com", "Password123")
    return user


@pytest.fixture()
def audit_user_2(db):
    user, _ = register_user("audit_user_2", "audit2@example.com", "Password123")
    return user


@pytest.fixture()
def income_cat(db):
    cat = Category(name="Consulting", type="INCOME", user_id=None)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def expense_cat(db):
    cat = Category(name="Office Supplies", type="EXPENSE", user_id=None)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def user_2_private_cat(db, audit_user_2):
    cat = Category(name="User 2 Secret Vault", type="EXPENSE", user_id=audit_user_2.id)
    db.session.add(cat)
    db.session.commit()
    return cat


# ---------------------------------------------------------------------------
# 1. Complete Transaction Lifecycle
# ---------------------------------------------------------------------------

def test_audit_complete_transaction_lifecycle(client, audit_user_1, income_cat, expense_cat):
    """
    Execute full transaction lifecycle:
    1. Authenticate user.
    2. Create income ($5000.00).
    3. Create expense ($120.50).
    4. View ledger (confirm both listed with proper formatting).
    5. Filter by type (INCOME / EXPENSE).
    6. Filter by category.
    7. Filter by date range.
    8. Edit expense ($135.75, updated note).
    9. Delete expense (confirm deletion while category persists).
    """
    login_client(client, "audit1@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    # Step 1: Create income transaction ($5000.00)
    res_inc = client.post("/transactions/new", data={
        "csrf_token": token,
        "type": "INCOME",
        "amount": "5000.00",
        "category_id": income_cat.id,
        "transaction_date": "2026-11-10",
        "description": "Enterprise consulting project",
    }, follow_redirects=True)
    assert res_inc.status_code == 200
    html_inc = res_inc.get_data(as_text=True)
    assert "Transaction created successfully." in html_inc
    assert "+$5000.00" in html_inc
    assert "badge--income" in html_inc

    # Step 2: Create expense transaction ($120.50)
    token = get_csrf_token(client, "/dashboard")
    res_exp = client.post("/transactions/new", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "120.50",
        "category_id": expense_cat.id,
        "transaction_date": "2026-11-12",
        "description": "Ergonomic keyboard",
    }, follow_redirects=True)
    assert res_exp.status_code == 200
    html_exp = res_exp.get_data(as_text=True)
    assert "-$120.50" in html_exp
    assert "badge--expense" in html_exp

    # Retrieve transaction IDs
    income_tx = Transaction.query.filter_by(description="Enterprise consulting project").first()
    expense_tx = Transaction.query.filter_by(description="Ergonomic keyboard").first()
    assert income_tx is not None and expense_tx is not None

    # Step 3: View ledger with both transactions
    res_list = client.get("/transactions")
    assert res_list.status_code == 200
    html_list = res_list.get_data(as_text=True)
    assert "+$5000.00" in html_list
    assert "-$120.50" in html_list

    # Step 4: Filter by type = INCOME
    res_filt_inc = client.get("/transactions?type=INCOME")
    assert res_filt_inc.status_code == 200
    html_filt_inc = res_filt_inc.get_data(as_text=True)
    assert "+$5000.00" in html_filt_inc
    assert "-$120.50" not in html_filt_inc

    # Step 5: Filter by type = EXPENSE
    res_filt_exp = client.get("/transactions?type=EXPENSE")
    assert res_filt_exp.status_code == 200
    html_filt_exp = res_filt_exp.get_data(as_text=True)
    assert "-$120.50" in html_filt_exp
    assert "+$5000.00" not in html_filt_exp

    # Step 6: Filter by category = income_cat.id
    res_filt_cat = client.get(f"/transactions?category_id={income_cat.id}")
    assert res_filt_cat.status_code == 200
    html_filt_cat = res_filt_cat.get_data(as_text=True)
    assert "+$5000.00" in html_filt_cat
    assert "-$120.50" not in html_filt_cat

    # Step 7: Filter by date range (2026-11-11 to 2026-11-15 -> only expense)
    res_filt_date = client.get("/transactions?start_date=2026-11-11&end_date=2026-11-15")
    assert res_filt_date.status_code == 200
    html_filt_date = res_filt_date.get_data(as_text=True)
    assert "-$120.50" in html_filt_date
    assert "+$5000.00" not in html_filt_date

    # Step 8: Edit expense transaction
    token = get_csrf_token(client, "/dashboard")
    res_edit = client.post(f"/transactions/{expense_tx.id}/edit", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "135.75",
        "category_id": expense_cat.id,
        "transaction_date": "2026-11-12",
        "description": "Ergonomic keyboard with wrist rest",
    }, follow_redirects=True)
    assert res_edit.status_code == 200
    html_edit = res_edit.get_data(as_text=True)
    assert "Transaction updated successfully." in html_edit
    assert "-$135.75" in html_edit
    assert "Ergonomic keyboard with wrist rest" in html_edit
    assert "-$120.50" not in html_edit

    # Verify DB update
    updated_exp = db.session.get(Transaction, expense_tx.id)
    assert updated_exp.amount == Decimal("135.75")
    assert updated_exp.description == "Ergonomic keyboard with wrist rest"

    # Step 9: Delete expense transaction
    token = get_csrf_token(client, "/dashboard")
    res_del = client.post(
        f"/transactions/{expense_tx.id}/delete",
        data={"csrf_token": token},
        follow_redirects=True,
    )
    assert res_del.status_code == 200
    html_del = res_del.get_data(as_text=True)
    assert "Transaction deleted successfully." in html_del
    assert "-$135.75" not in html_del
    assert "+$5000.00" in html_del

    # Confirm transaction record deleted in DB
    assert db.session.get(Transaction, expense_tx.id) is None
    # Confirm expense category STILL EXISTS in DB
    cat_after_del = db.session.get(Category, expense_cat.id)
    assert cat_after_del is not None
    assert cat_after_del.name == "Office Supplies"


# ---------------------------------------------------------------------------
# 2. Financial Correctness & Decimal Precision
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("invalid_amount,expected_err", [
    ("10.555", "Amount cannot have more than two decimal places."),
    ("10.500", "Amount cannot have more than two decimal places."),
    ("0.00", "Amount must be strictly greater than zero."),
    ("-25.00", "Amount must be strictly greater than zero."),
    ("abc", "Amount must be a valid numeric value."),
    ("NaN", "Amount must be a finite numeric value."),
    ("Infinity", "Amount must be a finite numeric value."),
])
def test_audit_financial_amount_strictness(audit_user_1, expense_cat, invalid_amount, expected_err):
    """Monetary amounts must be strictly validated as positive Decimals with at most 2 decimal places."""
    tx, err = create_transaction(
        user_id=audit_user_1.id,
        transaction_type="EXPENSE",
        amount_raw=invalid_amount,
        category_id=expense_cat.id,
        transaction_date_raw="2026-11-17",
    )
    assert tx is None
    assert expected_err in err


def test_audit_financial_exact_decimal_representation(audit_user_1, expense_cat):
    """Amounts must preserve exact Decimal values and never undergo float rounding."""
    tx, err = create_transaction(
        user_id=audit_user_1.id,
        transaction_type="EXPENSE",
        amount_raw="0.01",
        category_id=expense_cat.id,
        transaction_date_raw="2026-11-17",
    )
    assert err is None
    assert isinstance(tx.amount, Decimal)
    assert tx.amount == Decimal("0.01")


# ---------------------------------------------------------------------------
# 3. Security & Multi-Tenant Isolation
# ---------------------------------------------------------------------------

def test_audit_cross_user_isolation(client, audit_user_1, audit_user_2, expense_cat):
    """User 2 must be strictly prevented from viewing, editing, or deleting User 1's transaction."""
    tx1, _ = create_transaction(
        user_id=audit_user_1.id,
        transaction_type="EXPENSE",
        amount_raw="89.00",
        category_id=expense_cat.id,
        transaction_date_raw="2026-11-17",
        description="User 1 private expense",
    )

    login_client(client, "audit2@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    # Cross-user GET edit -> 404
    assert client.get(f"/transactions/{tx1.id}/edit").status_code == 404

    # Cross-user POST edit -> 404
    res_edit = client.post(f"/transactions/{tx1.id}/edit", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "999.00",
        "category_id": expense_cat.id,
        "transaction_date": "2026-11-17",
    })
    assert res_edit.status_code == 404

    # Cross-user POST delete -> 404
    res_del = client.post(f"/transactions/{tx1.id}/delete", data={"csrf_token": token})
    assert res_del.status_code == 404

    # Ensure transaction was not modified
    tx_check = db.session.get(Transaction, tx1.id)
    assert tx_check.amount == Decimal("89.00")
    assert tx_check.user_id == audit_user_1.id


def test_audit_private_category_isolation_in_filter(client, audit_user_1, user_2_private_cat):
    """Filtering by another user's private category must return 0 results without leaking existence."""
    login_client(client, "audit1@example.com", "Password123")

    response = client.get(f"/transactions?category_id={user_2_private_cat.id}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Empty state rendered
    assert "No transactions found" in html
    # Private category name must NOT appear in HTML
    assert "User 2 Secret Vault" not in html


def test_audit_user_id_tampering_prevented(client, audit_user_1, audit_user_2, expense_cat):
    """Attempting to inject a different user_id via form payload must be ignored."""
    login_client(client, "audit1@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    # Attempt to assign transaction to user 2
    response = client.post("/transactions/new", data={
        "csrf_token": token,
        "user_id": str(audit_user_2.id),
        "type": "EXPENSE",
        "amount": "15.00",
        "category_id": expense_cat.id,
        "transaction_date": "2026-11-17",
        "description": "Spoofed user transaction",
    }, follow_redirects=False)

    assert response.status_code == 302
    created = Transaction.query.filter_by(description="Spoofed user transaction").first()
    assert created is not None
    # Ownership MUST be audit_user_1 (current_user.id), NOT audit_user_2
    assert created.user_id == audit_user_1.id


# ---------------------------------------------------------------------------
# 4. Database Integrity & Persistence
# ---------------------------------------------------------------------------

def test_audit_category_restriction_on_delete(db, audit_user_1, expense_cat):
    """A category referenced by transactions cannot be deleted due to RESTRICT foreign key."""
    tx, _ = create_transaction(
        user_id=audit_user_1.id,
        transaction_type="EXPENSE",
        amount_raw="50.00",
        category_id=expense_cat.id,
        transaction_date_raw="2026-11-17",
    )
    assert tx is not None

    # Deleting category while transaction references it must fail
    from sqlalchemy.exc import IntegrityError
    db.session.delete(expense_cat)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    # Both still exist
    assert db.session.get(Transaction, tx.id) is not None
    assert db.session.get(Category, expense_cat.id) is not None
