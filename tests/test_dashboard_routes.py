"""
Route and UI integration tests for Milestone 1.6 — Stage 2: Dashboard Routes and UI.

Covers:
  - Authentication requirement (@login_required redirects unauthenticated requests).
  - Dashboard HTTP 200 response for authenticated users.
  - Correct rendering of summary cards (All-Time Balance, Income, Expense, Net Savings, Savings Rate).
  - Selected month query parameter handling (?month=YYYY-MM).
  - Previous and Next month navigation and future navigation prevention.
  - Recent transactions table and link to full transaction ledger.
  - Category expense breakdown table with transaction counts, amounts, and percentages.
  - First-time user empty state with call to action.
  - Selected month with zero activity preserving all-time net balance.
  - Tenant data isolation between different users.
  - Invalid month parameter safe fallback.
"""
from datetime import date
from decimal import Decimal
import json
import re
import pytest

from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.auth_service import register_user
from app.services.transaction_service import create_transaction
from tests.test_transaction_routes import get_csrf_token, login_client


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


# ---------------------------------------------------------------------------
# 1. Authentication Requirement
# ---------------------------------------------------------------------------

def test_dashboard_requires_authentication(client):
    """Unauthenticated GET /dashboard must redirect to /auth/login with next parameter."""
    response = client.get("/dashboard")
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]
    assert "next=" in response.headers["Location"]


def test_dashboard_authenticated_http_200(client, user_a):
    """Authenticated user accessing /dashboard receives HTTP 200."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/dashboard")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Dashboard" in html
    assert user_a.username in html


# ---------------------------------------------------------------------------
# 2. Summary Values & Metrics Rendering
# ---------------------------------------------------------------------------

def test_dashboard_summary_values_rendered(client, user_a, sys_categories):
    """Renders formatted values for All-Time Balance, Period Income, Expense, Net Savings, and Savings Rate."""
    login_client(client, "usera@example.com", "Password123")

    # In October 2026:
    create_transaction(user_a.id, "INCOME", "5000.00", sys_categories["salary"].id, "2026-10-01")
    create_transaction(user_a.id, "EXPENSE", "1500.00", sys_categories["rent"].id, "2026-10-05")
    create_transaction(user_a.id, "EXPENSE", "500.00", sys_categories["groceries"].id, "2026-10-10")

    # Request dashboard for October 2026
    response = client.get("/dashboard?month=2026-10")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # All-Time Balance: $3000.00
    assert "$3000.00" in html
    assert "All-Time Net Balance" in html

    # October Period: Income +$5000.00, Expenses -$2000.00, Net Savings +$3000.00, Savings Rate 60.0%
    assert "+$5000.00" in html
    assert "-$2000.00" in html
    assert "+$3000.00" in html
    assert "60.0%" in html


# ---------------------------------------------------------------------------
# 3. Monthly Navigation & Future Month Restriction
# ---------------------------------------------------------------------------

def test_dashboard_month_navigation_and_future_restriction(client, user_a, sys_categories):
    """Navigating past months provides valid Prev/Next links; current month disables Next Month."""
    login_client(client, "usera@example.com", "Password123")
    today = date.today()

    # Activity in current month
    curr_month_str = today.strftime("%Y-%m")
    create_transaction(user_a.id, "INCOME", "1000.00", sys_categories["salary"].id, today.strftime("%Y-%m-%d"))

    # Viewing current month
    res_curr = client.get("/dashboard")
    assert res_curr.status_code == 200
    html_curr = res_curr.get_data(as_text=True)

    # Next month button must be disabled when on current month
    assert "btn--disabled" in html_curr
    assert "Future months cannot be selected" in html_curr

    # Viewing previous month
    prev_m = today.month - 1 or 12
    prev_y = today.year if today.month > 1 else today.year - 1
    prev_month_str = f"{prev_y:04d}-{prev_m:02d}"

    res_prev = client.get(f"/dashboard?month={prev_month_str}")
    assert res_prev.status_code == 200
    html_prev = res_prev.get_data(as_text=True)

    # Viewing past month allows next month navigation back to current month
    assert f'href="/dashboard?month={curr_month_str}"' in html_prev


# ---------------------------------------------------------------------------
# 4. Recent Transactions Display
# ---------------------------------------------------------------------------

def test_dashboard_recent_transactions_display(client, user_a, sys_categories):
    """Recent transactions section shows latest transactions with details and link to full history."""
    login_client(client, "usera@example.com", "Password123")

    create_transaction(user_a.id, "EXPENSE", "45.00", sys_categories["groceries"].id, "2026-10-10", description="Supermarket haul")
    create_transaction(user_a.id, "INCOME", "2500.00", sys_categories["salary"].id, "2026-10-15", description="Biweekly salary")

    response = client.get("/dashboard?month=2026-10")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "Recent Transactions" in html
    assert "Supermarket haul" in html
    assert "Biweekly salary" in html
    assert "Groceries" in html
    assert "Salary" in html
    assert "-$45.00" in html
    assert "+$2500.00" in html
    assert '<a href="/transactions"' in html
    assert "View All" in html


# ---------------------------------------------------------------------------
# 5. Category Breakdown Display
# ---------------------------------------------------------------------------

def test_dashboard_category_breakdown_display(client, user_a, sys_categories):
    """Category spending table displays category names, transaction count, amounts, and percentages."""
    login_client(client, "usera@example.com", "Password123")

    create_transaction(user_a.id, "EXPENSE", "750.00", sys_categories["rent"].id, "2026-10-02")
    create_transaction(user_a.id, "EXPENSE", "250.00", sys_categories["groceries"].id, "2026-10-05")

    response = client.get("/dashboard?month=2026-10")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "Expense by Category" in html
    assert "Housing &amp; Rent" in html or "Housing & Rent" in html
    assert "-$750.00" in html
    assert "75.0%" in html
    assert "Groceries" in html
    assert "-$250.00" in html
    assert "25.0%" in html


# ---------------------------------------------------------------------------
# 6. First-Time User Empty State
# ---------------------------------------------------------------------------

def test_dashboard_first_time_user_empty_state(client, user_a):
    """New user with zero transactions sees friendly welcome and call to action without broken tables."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/dashboard")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "Welcome to SpendWise!" in html
    assert "Add Your First Transaction" in html
    assert '<a href="/transactions/new"' in html
    # Metric cards grid should not be rendered for brand new account
    assert "All-Time Net Balance" not in html


# ---------------------------------------------------------------------------
# 7. Selected Month with No Activity
# ---------------------------------------------------------------------------

def test_dashboard_selected_month_no_activity(client, user_a, sys_categories):
    """Viewing an inactive month displays true all-time balance, $0 monthly stats, and an info notice."""
    login_client(client, "usera@example.com", "Password123")

    # Transaction in October
    create_transaction(user_a.id, "INCOME", "3000.00", sys_categories["salary"].id, "2026-10-15")

    # View September (zero transactions)
    response = client.get("/dashboard?month=2026-09")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # True all-time balance preserved
    assert "$3000.00" in html
    assert "All-Time Net Balance" in html

    # Monthly stats reflect zero activity
    assert "+$0.00" in html
    assert "-$0.00" in html
    assert "0.0%" in html
    assert "No transactions recorded in September 2026." in html
    assert "No expense transactions recorded for September 2026." in html


# ---------------------------------------------------------------------------
# 8. User Data Isolation
# ---------------------------------------------------------------------------

def test_dashboard_user_data_isolation(client, user_a, user_b, sys_categories):
    """User B cannot view User A's financial totals or transactions on /dashboard."""
    # User A records $10,000 income
    create_transaction(user_a.id, "INCOME", "10000.00", sys_categories["salary"].id, "2026-10-01", description="User A Secret Salary")

    # Log in as User B (0 transactions)
    login_client(client, "userb@example.com", "Password123")
    response = client.get("/dashboard?month=2026-10")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # User B must not see User A's data
    assert "$10000.00" not in html
    assert "User A Secret Salary" not in html
    assert "Welcome to SpendWise!" in html


# ---------------------------------------------------------------------------
# 9. Invalid Month Fallback
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("invalid_param", [
    "invalid",
    "2026-13",
    "2026-00",
    "2026/10",
    "3000-01",  # Future month
])
def test_dashboard_invalid_month_fallback(client, user_a, sys_categories, invalid_param):
    """Invalid or future month query parameters safely fall back to the current month."""
    login_client(client, "usera@example.com", "Password123")
    create_transaction(user_a.id, "INCOME", "100.00", sys_categories["salary"].id, "2026-10-01")

    response = client.get(f"/dashboard?month={invalid_param}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    today = date.today()
    assert today.strftime("%B %Y") in html


# ---------------------------------------------------------------------------
# 10. Milestone 1.6 — Stage 3: Charts & Visualizations
# ---------------------------------------------------------------------------

def extract_chart_payload(html: str) -> dict:
    """Extract and parse the JSON payload from the #dashboard-chart-data script tag."""
    pattern = r'<script id="dashboard-chart-data" type="application/json">\s*(\{.*?\})\s*</script>'
    match = re.search(pattern, html, re.DOTALL)
    assert match is not None, "Script tag #dashboard-chart-data not found in rendered HTML"
    return json.loads(match.group(1))


def test_dashboard_chart_payload_json_structure(client, user_a, sys_categories):
    """Authenticated user receives valid, structured JSON chart payload with trend and breakdown."""
    login_client(client, "usera@example.com", "Password123")

    create_transaction(user_a.id, "INCOME", "5000.00", sys_categories["salary"].id, "2026-10-01")
    create_transaction(user_a.id, "EXPENSE", "1500.00", sys_categories["rent"].id, "2026-10-05")
    create_transaction(user_a.id, "EXPENSE", "500.00", sys_categories["groceries"].id, "2026-10-10")

    response = client.get("/dashboard?month=2026-10")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Canvas and asset elements present
    assert 'id="trendChart"' in html
    assert 'id="categoryChart"' in html
    assert "chart.umd.min.js" in html
    assert "dashboard.js" in html

    # Parse JSON payload
    payload = extract_chart_payload(html)
    assert payload["has_expenses"] is True

    # 6-month trend structure
    trend = payload["trend"]
    assert len(trend["labels"]) == 6
    assert len(trend["income"]) == 6
    assert len(trend["expense"]) == 6
    assert trend["labels"][-1] == "Oct"
    assert trend["full_labels"][-1] == "Oct 2026"
    assert trend["income"][-1] == 5000.0
    assert trend["expense"][-1] == 2000.0

    # Category breakdown structure
    categories = payload["categories"]
    assert len(categories["labels"]) == 2
    assert "Housing & Rent" in categories["labels"]
    assert "Groceries" in categories["labels"]
    assert 1500.0 in categories["amounts"]
    assert 500.0 in categories["amounts"]
    assert 75.0 in categories["percentages"]
    assert 25.0 in categories["percentages"]


def test_dashboard_chart_payload_empty_expenses(client, user_a, sys_categories):
    """When user has income but zero expenses in selected month, categoryChart is omitted and empty state shown."""
    login_client(client, "usera@example.com", "Password123")
    create_transaction(user_a.id, "INCOME", "3000.00", sys_categories["salary"].id, "2026-10-01")

    response = client.get("/dashboard?month=2026-10")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Trend chart canvas is present
    assert 'id="trendChart"' in html

    # Category chart canvas should be replaced by empty state notice
    assert 'id="categoryChart"' not in html
    assert "chart-empty-state" in html
    assert "No expenses recorded" in html

    # JSON payload reflects has_expenses=False and empty category data
    payload = extract_chart_payload(html)
    assert payload["has_expenses"] is False
    assert payload["categories"]["labels"] == []
    assert payload["categories"]["amounts"] == []
    assert payload["categories"]["percentages"] == []


def test_dashboard_chart_payload_xss_escaping(client, user_a):
    """XSS injection attempts in category names are safely escaped in JSON and do not break HTML."""
    login_client(client, "usera@example.com", "Password123")

    # Create category with malicious payload name
    xss_name = '<script>alert("xss")</script>'
    xss_cat = Category(name=xss_name, type="EXPENSE", user_id=user_a.id)
    db.session.add(xss_cat)
    db.session.commit()

    create_transaction(user_a.id, "EXPENSE", "100.00", xss_cat.id, "2026-10-01")

    response = client.get("/dashboard?month=2026-10")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # The raw string '<script>alert("xss")</script>' must NOT appear unescaped in the HTML body as executable JS
    assert '<script id="dashboard-chart-data"' in html
    # Jinja's tojson escapes '<' to '\u003c' preventing script breakout
    assert '<script>alert("xss")</script>' not in html

    # JSON payload is valid and correctly unescapes via standard JSON parser
    payload = extract_chart_payload(html)
    assert xss_name in payload["categories"]["labels"]


def test_dashboard_static_chart_assets_served(client):
    """Static assets chart.umd.min.js and dashboard.js are served with HTTP 200."""
    # Chart.js library
    resp_lib = client.get("/static/js/chart.umd.min.js")
    assert resp_lib.status_code == 200
    content_lib = resp_lib.get_data(as_text=True)
    assert "Chart.js" in content_lib
    assert "MIT License" in content_lib or "MIT" in content_lib

    # Dashboard chart script
    resp_script = client.get("/static/js/dashboard.js")
    assert resp_script.status_code == 200
    content_script = resp_script.get_data(as_text=True)
    assert "trendChart" in content_script
    assert "categoryChart" in content_script


def test_dashboard_first_time_user_no_charts(client, user_a):
    """First-time user with zero transactions sees the onboarding hero and no chart canvases."""
    login_client(client, "usera@example.com", "Password123")

    response = client.get("/dashboard")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "Welcome to SpendWise!" in html
    assert 'id="dashboard-chart-data"' not in html
    assert 'id="trendChart"' not in html
    assert 'id="categoryChart"' not in html
