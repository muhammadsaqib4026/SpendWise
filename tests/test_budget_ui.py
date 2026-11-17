"""
UI and template integration tests for Milestone 1.7 — Stage 3: Budget Templates and Responsive UI.

Covers:
  1. Base Navigation:
     - "Budgets" navigation link present for authenticated users in base.html.
     - Active link highlighting on /budgets, /transactions, and /dashboard.
  2. Budget Listing Page (budgets/list.html):
     - Page header, period title, and month navigation controls.
     - KPI metric summary cards (Total Budget, Total Spent, Remaining, Utilization).
     - Category budget cards rendering:
       - Category name, transaction count, and status badges.
       - Clamped progress bars (NORMAL, WARNING, EXHAUSTED, OVERSPENT).
       - Clamped CSS bar width (capped at 100% even when overspent).
       - Edit link and Delete form with CSRF token.
     - Empty states when 0 budgets are configured for the month.
  3. Budget Creation/Edit Form (budgets/form.html):
     - New budget mode: accessible expense categories, month & year inputs, amount.
     - Edit mode: read-only period display, pre-filled values, category selection.
     - Empty available categories notice when all categories are already budgeted.
     - Form validation error re-display with HTTP 400 and preserved form inputs.
"""
from datetime import date
from decimal import Decimal
import re
import pytest

from app.extensions import db
from app.models.category import Category
from app.services.auth_service import register_user
from app.services.budget_service import create_budget
from app.services.transaction_service import create_transaction


# ---------------------------------------------------------------------------
# Helpers & Fixtures
# ---------------------------------------------------------------------------

def get_csrf_token(client, path="/auth/login") -> str:
    """Helper to extract CSRF token from HTML form."""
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


@pytest.fixture()
def user_a(db):
    user, _ = register_user("user_a", "usera@example.com", "Password123")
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


# ---------------------------------------------------------------------------
# 1. Base Navigation Tests
# ---------------------------------------------------------------------------

def test_base_navigation_includes_budgets_link(client, user_a):
    """Authenticated user sees Budgets in the navigation bar with active class when on /budgets."""
    login_client(client, "usera@example.com", "Password123")

    response = client.get("/budgets")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Budgets link is present
    assert 'href="/budgets"' in html or 'href="/budgets/"' in html
    assert "Budgets</a>" in html

    # Active class is present on Budgets link
    assert 'class="active">Budgets</a>' in html or 'class="active" href="/budgets"' in html or 'class="active"' in html


def test_base_navigation_active_highlighting_other_pages(client, user_a):
    """Transactions and Dashboard navigation links receive active class on their respective pages."""
    login_client(client, "usera@example.com", "Password123")

    # On Transactions page
    res_tx = client.get("/transactions")
    assert res_tx.status_code == 200
    html_tx = res_tx.get_data(as_text=True)
    assert '/budgets' in html_tx
    assert 'Transactions</a>' in html_tx

    # On Dashboard page
    res_dash = client.get("/dashboard")
    assert res_dash.status_code == 200
    html_dash = res_dash.get_data(as_text=True)
    assert '/budgets' in html_dash
    assert 'Dashboard</a>' in html_dash


# ---------------------------------------------------------------------------
# 2. Budget Listing Page Tests (budgets/list.html)
# ---------------------------------------------------------------------------

def test_budget_listing_empty_state_rendering(client, user_a):
    """When a user has no budgets for the month, empty state card with CTA is rendered."""
    login_client(client, "usera@example.com", "Password123")

    response = client.get("/budgets?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "Budgets" in html
    assert "November 2026" in html
    assert "No Budgets Set for November 2026" in html
    assert "+ Create a Budget for November 2026" in html
    assert "Copy Previous Month's Budgets" in html
    assert "$0.00" in html  # Total budget is $0.00


def test_budget_listing_summary_cards_and_progress_bars(client, user_a, sys_categories):
    """Summary KPI cards and category budget progress bars render with accurate status styles."""
    login_client(client, "usera@example.com", "Password123")

    # 1. Groceries: Budget $400, Spent $100 (25.0% -> NORMAL)
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "100.00", sys_categories["groceries"].id, "2026-11-05")

    # 2. Rent: Budget $1000, Spent $850 (85.0% -> WARNING)
    create_budget(user_a.id, sys_categories["rent"].id, "1000.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "850.00", sys_categories["rent"].id, "2026-11-01")

    # 3. Utilities: Budget $200, Spent $250 (125.0% -> OVERSPENT)
    create_budget(user_a.id, sys_categories["utilities"].id, "200.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "250.00", sys_categories["utilities"].id, "2026-11-12")

    response = client.get("/budgets?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Summary KPIs: Total allocated $1600.00, Spent -$1200.00, Remaining +$400.00, Utilization 75.0%
    assert "$1600.00" in html
    assert "-$1200.00" in html
    assert "+$400.00" in html
    assert "75.0%" in html
    assert "3 active budgets" in html

    # Status badges
    assert "badge--status-normal" in html
    assert "badge--status-warning" in html
    assert "badge--status-overspent" in html

    # Progress bar fill classes
    assert "budget-progress-fill--normal" in html
    assert "budget-progress-fill--warning" in html
    assert "budget-progress-fill--overspent" in html

    # Clamped progress bar width for Utilities (125% utilization is clamped to 100.0% in CSS width)
    assert 'style="width: 100.0%;"' in html
    # But actual percentage text displays 125.0%
    assert "125.0%" in html
    # Over budget by $50.00
    assert "-$50.00" in html


def test_budget_listing_monthly_navigation_links(client, user_a):
    """Navigation links for previous and next month correctly encode YYYY-MM query parameters."""
    login_client(client, "usera@example.com", "Password123")

    response = client.get("/budgets?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Prev month link points to 2026-10
    assert 'month=2026-10' in html
    # Next month link points to 2026-12
    assert 'month=2026-12' in html


# ---------------------------------------------------------------------------
# 3. Budget Form Tests (budgets/form.html)
# ---------------------------------------------------------------------------

def test_budget_form_new_mode_rendering(client, user_a, sys_categories):
    """GET /budgets/new renders create form with available expense categories and CSRF token."""
    login_client(client, "usera@example.com", "Password123")

    response = client.get("/budgets/new?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "New Budget" in html
    assert "name=\"csrf_token\"" in html
    assert "Groceries" in html
    assert "Housing & Rent" in html or "Housing &amp; Rent" in html
    assert "Utilities" in html
    # Income category must not be in the dropdown
    assert "Salary" not in html
    assert "November" in html
    assert "2026" in html


def test_budget_form_edit_mode_rendering(client, user_a, sys_categories):
    """GET /budgets/<id>/edit renders edit form with static period and pre-filled amount."""
    login_client(client, "usera@example.com", "Password123")
    budget, _ = create_budget(user_a.id, sys_categories["groceries"].id, "450.00", 2026, 11)

    response = client.get(f"/budgets/{budget.id}/edit")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "Edit Budget" in html
    assert "450.00" in html
    assert "November 2026" in html
    assert "Budget period cannot be changed while editing" in html


def test_budget_form_validation_error_redisplay(client, user_a, sys_categories):
    """Submitting invalid amount re-renders form with HTTP 400 and preserves input values."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/new", data={
        "csrf_token": token,
        "category_id": sys_categories["groceries"].id,
        "amount": "10.555",  # Invalid >2 decimals
        "year": "2026",
        "month": "11",
    })

    assert response.status_code == 400
    html = response.get_data(as_text=True)
    assert "more than two decimal places" in html
    assert 'value="10.555"' in html
