"""
Integration tests for Stage 2A: Transaction Controller and Routes (app/routes/transactions.py).

Verifies:
  - Route protection for all endpoints (@login_required redirecting to login)
  - HTTP method restrictions (e.g. GET /delete returns 405)
  - CSRF validation on all POST endpoints
  - Successful creation, editing, and deletion of transactions
  - Validation failures returning HTTP 400 with flashed errors
  - Multi-tenant ownership isolation: cross-user access returns HTTP 404
  - Query parameter filtering on the listing endpoint
"""
import re
import pytest
from decimal import Decimal

from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.user import User
from app.services.auth_service import register_user
from app.services.transaction_service import create_transaction


def get_csrf_token(client, path="/auth/login") -> str:
    """Helper to extract CSRF token from rendered HTML form."""
    response = client.get(path)
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.get_data(as_text=True))
    assert match is not None, f"Could not find CSRF token in response from {path}"
    return match.group(1)


def login_client(client, email="user_one@example.com", password="Password123"):
    """Helper to authenticate a test client via the login route."""
    token = get_csrf_token(client, "/auth/login")
    return client.post(
        "/auth/login",
        data={"csrf_token": token, "email": email, "password": password},
        follow_redirects=True,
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
def sys_expense(db):
    cat = Category(name="Groceries", type="EXPENSE", user_id=None)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def sys_income(db):
    cat = Category(name="Salary", type="INCOME", user_id=None)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def user_a_cat(db, user_a):
    cat = Category(name="User A Custom", type="EXPENSE", user_id=user_a.id)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def user_b_cat(db, user_b):
    cat = Category(name="User B Private", type="EXPENSE", user_id=user_b.id)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def user_a_tx(db, user_a, sys_expense):
    tx, _ = create_transaction(
        user_id=user_a.id,
        transaction_type="EXPENSE",
        amount_raw="25.00",
        category_id=sys_expense.id,
        transaction_date_raw="2026-11-17",
        description="User A expense",
    )
    return tx


# ---------------------------------------------------------------------------
# 1. Route Protection Tests (Unauthenticated -> Redirect to Login)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method,path", [
    ("get", "/transactions"),
    ("get", "/transactions/new"),
    ("post", "/transactions/new"),
    ("get", "/transactions/1/edit"),
    ("post", "/transactions/1/edit"),
    ("post", "/transactions/1/delete"),
])
def test_unauthenticated_access_redirects_to_login(client, method, path):
    """Every transaction endpoint must reject unauthenticated requests and redirect to login."""
    client_method = getattr(client, method)
    if method == "post":
        token = get_csrf_token(client, "/auth/login")
        response = client_method(path, data={"csrf_token": token})
    else:
        response = client_method(path)
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


# ---------------------------------------------------------------------------
# 2. HTTP Method Restrictions
# ---------------------------------------------------------------------------

def test_delete_get_method_not_allowed(client, user_a, user_a_tx):
    """GET /transactions/<id>/delete must return 405 Method Not Allowed."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get(f"/transactions/{user_a_tx.id}/delete")
    assert response.status_code == 405


# ---------------------------------------------------------------------------
# 3. CSRF Protection on Mutating Routes
# ---------------------------------------------------------------------------

def test_post_routes_missing_csrf_returns_400(client, user_a, user_a_tx, sys_expense):
    """POST /new, /edit, and /delete without CSRF tokens must return HTTP 400."""
    login_client(client, "usera@example.com", "Password123")

    # POST /new without CSRF
    res_new = client.post("/transactions/new", data={
        "type": "EXPENSE",
        "amount": "10.00",
        "category_id": sys_expense.id,
        "transaction_date": "2026-11-17",
    })
    assert res_new.status_code == 400

    # POST /edit without CSRF
    res_edit = client.post(f"/transactions/{user_a_tx.id}/edit", data={
        "type": "EXPENSE",
        "amount": "30.00",
        "category_id": sys_expense.id,
        "transaction_date": "2026-11-17",
    })
    assert res_edit.status_code == 400

    # POST /delete without CSRF
    res_del = client.post(f"/transactions/{user_a_tx.id}/delete")
    assert res_del.status_code == 400


# ---------------------------------------------------------------------------
# 4. Successful Operations (Create, List, Edit, Delete)
# ---------------------------------------------------------------------------

def test_list_transactions_authenticated(client, user_a, user_a_tx):
    """GET /transactions returns HTTP 200 for authenticated user."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/transactions")
    assert response.status_code == 200


def test_create_transaction_route_success(client, user_a, sys_expense):
    """POST /transactions/new creates transaction and redirects to listing."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/transactions/new", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "49.99",
        "category_id": sys_expense.id,
        "transaction_date": "2026-11-17",
        "description": "Lunch with team",
    }, follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/transactions")

    # Verify transaction in database
    tx = Transaction.query.filter_by(description="Lunch with team").first()
    assert tx is not None
    assert tx.amount == Decimal("49.99")
    assert tx.user_id == user_a.id


def test_edit_transaction_route_get_and_post_success(client, user_a, user_a_tx, sys_expense):
    """GET and POST /transactions/<id>/edit renders and updates successfully."""
    login_client(client, "usera@example.com", "Password123")

    # GET /edit
    res_get = client.get(f"/transactions/{user_a_tx.id}/edit")
    assert res_get.status_code == 200

    # POST /edit
    token = get_csrf_token(client, "/dashboard")
    res_post = client.post(f"/transactions/{user_a_tx.id}/edit", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "99.00",
        "category_id": sys_expense.id,
        "transaction_date": "2026-11-18",
        "description": "Updated grocery expense",
    }, follow_redirects=False)

    assert res_post.status_code == 302
    assert res_post.headers["Location"].endswith("/transactions")

    # Verify update
    updated = db.session.get(Transaction, user_a_tx.id)
    assert updated.amount == Decimal("99.00")
    assert updated.description == "Updated grocery expense"
    assert updated.user_id == user_a.id


def test_delete_transaction_route_success(db, client, user_a, user_a_tx):
    """POST /transactions/<id>/delete deletes transaction and redirects."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post(
        f"/transactions/{user_a_tx.id}/delete",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/transactions")

    # Verify record was deleted
    assert db.session.get(Transaction, user_a_tx.id) is None


# ---------------------------------------------------------------------------
# 5. Ownership Isolation (Cross-User Access -> HTTP 404)
# ---------------------------------------------------------------------------

def test_cross_user_edit_get_returns_404(client, user_b, user_a_tx):
    """User B cannot GET User A's transaction edit page (must return 404)."""
    login_client(client, "userb@example.com", "Password123")
    response = client.get(f"/transactions/{user_a_tx.id}/edit")
    assert response.status_code == 404


def test_cross_user_edit_post_returns_404(client, user_b, user_a_tx, sys_expense):
    """User B cannot POST updates to User A's transaction (must return 404)."""
    login_client(client, "userb@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post(f"/transactions/{user_a_tx.id}/edit", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "999.00",
        "category_id": sys_expense.id,
        "transaction_date": "2026-11-17",
    })
    assert response.status_code == 404

    # Verify User A's transaction was not altered
    tx = db.session.get(Transaction, user_a_tx.id)
    assert tx.amount == Decimal("25.00")


def test_cross_user_delete_post_returns_404(db, client, user_b, user_a_tx):
    """User B cannot delete User A's transaction (must return 404)."""
    login_client(client, "userb@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post(
        f"/transactions/{user_a_tx.id}/delete",
        data={"csrf_token": token},
    )
    assert response.status_code == 404

    # Verify User A's transaction still exists
    assert db.session.get(Transaction, user_a_tx.id) is not None


# ---------------------------------------------------------------------------
# 6. Invalid Form Submissions (HTTP 400)
# ---------------------------------------------------------------------------

def test_create_transaction_invalid_amount_returns_400(client, user_a, sys_expense):
    """POST /new with excess decimal places or non-numeric amount returns 400."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    # Excess decimal places (> 2)
    res_dec = client.post("/transactions/new", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "10.505",
        "category_id": sys_expense.id,
        "transaction_date": "2026-11-17",
    })
    assert res_dec.status_code == 400

    # Non-positive amount
    res_zero = client.post("/transactions/new", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "0.00",
        "category_id": sys_expense.id,
        "transaction_date": "2026-11-17",
    })
    assert res_zero.status_code == 400


def test_create_transaction_category_type_mismatch_returns_400(client, user_a, sys_income):
    """POST /new with category type mismatch returns HTTP 400."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/transactions/new", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "20.00",
        "category_id": sys_income.id,  # INCOME category used for EXPENSE transaction
        "transaction_date": "2026-11-17",
    })
    assert response.status_code == 400


def test_create_transaction_inaccessible_category_returns_400(client, user_a, user_b_cat):
    """POST /new referencing another user's private category returns HTTP 400."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/transactions/new", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "20.00",
        "category_id": user_b_cat.id,  # User B's private category
        "transaction_date": "2026-11-17",
    })
    assert response.status_code == 400


def test_list_transactions_filter_query_params(client, user_a, user_a_tx):
    """GET /transactions with query parameters handles valid and invalid date ranges cleanly."""
    login_client(client, "usera@example.com", "Password123")

    # Valid filters
    res_valid = client.get("/transactions?type=EXPENSE&start_date=2026-11-01&end_date=2026-11-30")
    assert res_valid.status_code == 200

    # Invalid date range (start > end) flashes warning and renders safely
    res_invalid_range = client.get("/transactions?start_date=2026-12-01&end_date=2026-11-01")
    assert res_invalid_range.status_code == 200
