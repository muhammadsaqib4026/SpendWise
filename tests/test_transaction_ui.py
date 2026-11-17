"""
UI and Frontend Integration tests for Stage 2B: Transaction Templates and Frontend Integration.

Verifies:
  - Navigation bar link to Transactions for authenticated users.
  - Transactions list view with empty state and populated ledger table.
  - Formatting of badges, monetary amounts, dates, and descriptions.
  - Inline deletion form with CSRF token and JavaScript confirmation prompt.
  - Filter card interface, category isolation, and filter value preservation.
  - Pagination controls and query parameter retention across pages.
  - Unified create/edit form pre-population and data retention on 400 errors.
  - Category data-type attributes and presence of client-side filtering script.
"""
import re
import pytest
from decimal import Decimal

from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.auth_service import register_user
from app.services.transaction_service import create_transaction


def get_csrf_token(client, path="/auth/login") -> str:
    """Helper to extract CSRF token from rendered HTML form."""
    response = client.get(path)
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.get_data(as_text=True))
    assert match is not None, f"Could not find CSRF token in response from {path}"
    return match.group(1)


def login_client(client, email="usera@example.com", password="Password123"):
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
def sys_groceries(db):
    cat = Category(name="Groceries", type="EXPENSE", user_id=None)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def sys_salary(db):
    cat = Category(name="Salary", type="INCOME", user_id=None)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def user_a_custom_cat(db, user_a):
    cat = Category(name="User A Books", type="EXPENSE", user_id=user_a.id)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def user_b_private_cat(db, user_b):
    cat = Category(name="User B Private Secret", type="EXPENSE", user_id=user_b.id)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def sample_transactions(db, user_a, sys_groceries, sys_salary):
    tx1, _ = create_transaction(
        user_id=user_a.id,
        transaction_type="EXPENSE",
        amount_raw="45.50",
        category_id=sys_groceries.id,
        transaction_date_raw="2026-11-15",
        description="Weekly supermarket grocery haul",
    )
    tx2, _ = create_transaction(
        user_id=user_a.id,
        transaction_type="INCOME",
        amount_raw="2500.00",
        category_id=sys_salary.id,
        transaction_date_raw="2026-11-16",
        description="Monthly tech salary",
    )
    return tx1, tx2


# ---------------------------------------------------------------------------
# 1. Navbar Visibility Tests
# ---------------------------------------------------------------------------

def test_navbar_transactions_link_authenticated(client, user_a):
    """Authenticated users must see the Transactions link in the main navigation bar."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/dashboard")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert '<a href="/transactions">Transactions</a>' in html


def test_navbar_transactions_link_unauthenticated(client):
    """Unauthenticated visitors must not see the Transactions link in the navigation bar."""
    response = client.get("/")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert '<a href="/transactions">Transactions</a>' not in html


# ---------------------------------------------------------------------------
# 2. List View & Empty State Tests
# ---------------------------------------------------------------------------

def test_transactions_list_empty_state(client, user_a):
    """When a user has no transactions, the empty state is displayed with a call to action."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/transactions")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "No transactions found" in html
    assert "You haven&#39;t recorded any transactions yet" in html or "You haven't recorded any transactions yet" in html
    assert "+ Add Transaction" in html
    assert '<table class="data-table"' not in html


def test_transactions_list_ledger_rendering(client, user_a, sample_transactions, sys_groceries, sys_salary):
    """The transaction ledger table renders formatted dates, badges, amounts, and actions."""
    tx1, tx2 = sample_transactions
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/transactions")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Table structure
    assert '<table class="data-table"' in html
    assert "Date" in html
    assert "Category" in html
    assert "Amount" in html
    assert "Actions" in html

    # Transaction 1: Expense
    assert "2026-11-15" in html
    assert "badge--expense" in html
    assert "EXPENSE" in html
    assert "Groceries" in html
    assert "Weekly supermarket grocery haul" in html
    assert "-$45.50" in html
    assert "amount--expense" in html

    # Transaction 2: Income
    assert "2026-11-16" in html
    assert "badge--income" in html
    assert "INCOME" in html
    assert "Salary" in html
    assert "Monthly tech salary" in html
    assert "+$2500.00" in html
    assert "amount--income" in html

    # Action links
    assert f'/transactions/{tx1.id}/edit' in html
    assert f'/transactions/{tx2.id}/edit' in html

    # Inline delete forms with CSRF and confirmation prompt
    assert f'action="/transactions/{tx1.id}/delete"' in html
    assert 'onsubmit="return confirm(&#39;Are you sure you want to delete this transaction?&#39;);"' in html or \
           'onsubmit="return confirm(\'Are you sure you want to delete this transaction?\');"' in html
    assert 'name="csrf_token"' in html


# ---------------------------------------------------------------------------
# 3. Filter Interface & Privacy Isolation
# ---------------------------------------------------------------------------

def test_filter_interface_elements_and_category_privacy(client, user_a, user_a_custom_cat, user_b_private_cat, sys_groceries):
    """Filter dropdown must include system & owned categories, but exclude other users' private categories."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/transactions")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Filter form elements
    assert '<form method="GET" action="/transactions"' in html
    assert 'name="type"' in html
    assert 'name="category_id"' in html
    assert 'name="start_date"' in html
    assert 'name="end_date"' in html
    assert "Apply Filters" in html
    assert '<a href="/transactions" class="btn btn--secondary">Clear</a>' in html

    # Category options: system category and user A custom category should be visible
    assert f'value="{sys_groceries.id}"' in html
    assert "Groceries" in html
    assert f'value="{user_a_custom_cat.id}"' in html
    assert "User A Books" in html

    # Multi-tenant isolation: User B's private category MUST NOT be rendered
    assert "User B Private Secret" not in html
    assert f'value="{user_b_private_cat.id}"' not in html


def test_filter_form_preserves_selected_values(client, user_a, sys_groceries):
    """Active filters should be preserved in form inputs upon GET submission."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get(
        f"/transactions?type=EXPENSE&category_id={sys_groceries.id}&start_date=2026-11-01&end_date=2026-11-30"
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert '<option value="EXPENSE" selected>Expense</option>' in html
    assert f'value="{sys_groceries.id}" selected' in html
    assert 'value="2026-11-01"' in html
    assert 'value="2026-11-30"' in html


# ---------------------------------------------------------------------------
# 4. Pagination & Query Preservation
# ---------------------------------------------------------------------------

def test_pagination_renders_and_preserves_active_filters(client, user_a, sys_groceries):
    """Pagination controls must render when items exceed per_page (15) and keep active query filters."""
    login_client(client, "usera@example.com", "Password123")

    # Create 18 transactions for user A
    for i in range(1, 19):
        create_transaction(
            user_id=user_a.id,
            transaction_type="EXPENSE",
            amount_raw=f"{i}.00",
            category_id=sys_groceries.id,
            transaction_date_raw="2026-11-17",
            description=f"Expense item #{i}",
        )

    # Request Page 1 with type=EXPENSE filter
    res_p1 = client.get("/transactions?type=EXPENSE&page=1")
    assert res_p1.status_code == 200
    html_p1 = res_p1.get_data(as_text=True)

    assert "Showing 15 of 18 transactions" in html_p1
    assert "Page 1 of 2" in html_p1
    # Check that pagination link to page 2 preserves active filters
    assert 'page=2' in html_p1
    assert 'type=EXPENSE' in html_p1

    # Request Page 2 with type=EXPENSE filter
    res_p2 = client.get("/transactions?type=EXPENSE&page=2")
    assert res_p2.status_code == 200
    html_p2 = res_p2.get_data(as_text=True)

    assert "Showing 3 of 18 transactions" in html_p2
    assert "Page 2 of 2" in html_p2
    assert 'page=1' in html_p2


# ---------------------------------------------------------------------------
# 5. Form Rendering & Supplementary JavaScript Tests
# ---------------------------------------------------------------------------

def test_new_transaction_form_rendering(client, user_a, sys_groceries, sys_salary, user_b_private_cat):
    """GET /transactions/new renders create form with CSRF, data-type attributes, and filtering script."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/transactions/new")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "New Transaction" in html
    assert '<form method="POST" action="/transactions/new"' in html
    assert 'name="csrf_token"' in html
    assert 'name="type"' in html
    assert 'name="amount"' in html
    assert 'name="category_id"' in html
    assert 'name="transaction_date"' in html
    assert 'name="description"' in html

    # Category data-type attributes for supplementary JS
    assert f'data-type="EXPENSE"' in html
    assert f'data-type="INCOME"' in html
    assert "Groceries" in html
    assert "Salary" in html

    # Privacy: User B's category is excluded
    assert "User B Private Secret" not in html

    # Client-side JavaScript logic is included
    assert "filterCategories" in html
    assert "addEventListener" in html


def test_edit_transaction_form_prepopulation(client, user_a, sample_transactions, sys_groceries):
    """GET /transactions/<id>/edit pre-populates form with existing transaction values."""
    tx1, _ = sample_transactions
    login_client(client, "usera@example.com", "Password123")
    response = client.get(f"/transactions/{tx1.id}/edit")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "Edit Transaction" in html
    assert f'action="/transactions/{tx1.id}/edit"' in html
    assert 'value="45.50"' in html
    assert f'value="{sys_groceries.id}"' in html
    assert 'value="2026-11-15"' in html
    assert 'value="Weekly supermarket grocery haul"' in html


def test_form_validation_failure_retains_submitted_data(client, user_a, sys_groceries):
    """When submission fails backend validation, form re-renders HTTP 400 and preserves user inputs."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/transactions/new")

    # Submit invalid amount (> 2 decimal places)
    response = client.post("/transactions/new", data={
        "csrf_token": token,
        "type": "EXPENSE",
        "amount": "19.999",
        "category_id": sys_groceries.id,
        "transaction_date": "2026-11-17",
        "description": "Invalid decimal attempt",
    })

    assert response.status_code == 400
    html = response.get_data(as_text=True)

    # Flashed error alert
    assert "alert--danger" in html
    assert "Amount cannot have more than two decimal places" in html

    # Preserved user input
    assert 'value="19.999"' in html
    assert 'value="Invalid decimal attempt"' in html
    assert 'value="2026-11-17"' in html
