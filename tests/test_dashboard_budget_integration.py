"""
Integration tests for Milestone 1.7 — Stage 4: Dashboard Budget Integration.

Verifies:
  1. Backend Integration:
     - Dashboard data bundle includes monthly budget summary for selected month.
     - Correct year and month are propagated from period parser to budget service.
     - Strict tenant data isolation between users.
     - Historical month selection loads accurate historical budgets.
     - Future month selection loads planned future budgets.
     - Exception resilience: budget fetch error gracefully falls back without breaking dashboard.
  2. UI Integration:
     - Dedicated Budget Overview section renders with KPI metrics.
     - Accurate Total Budget, Total Spent (positive amount), Remaining (+surplus / -deficit), and Utilization.
     - Alerts section displays WARNING (Approaching limit), EXHAUSTED (Budget fully used), and OVERSPENT (Budget exceeded).
     - Normal budgets display positive status message ("All categories are within their spending limits").
     - Zero-spending state handles budgets with $0.00 spent and full remaining balance.
     - No-budgets empty state shows informative message and "+ Create Budget" call to action.
     - "View All Budgets" link points directly to the registered budget listing endpoint.
     - Existing dashboard features (charts, recent transactions, category table, all-time balance) remain intact.
"""
from datetime import date
from decimal import Decimal
import pytest
from unittest.mock import patch

from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.auth_service import register_user
from app.services.budget_service import create_budget
from app.services.dashboard_service import get_dashboard_data, ZERO_MONEY, ZERO_PERCENT
from app.services.transaction_service import create_transaction
from tests.test_transaction_routes import get_csrf_token, login_client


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


# ---------------------------------------------------------------------------
# 1. Backend Integration Tests
# ---------------------------------------------------------------------------

def test_dashboard_data_includes_budget_summary(user_a, sys_categories):
    """get_dashboard_data must return a structured budget_summary key for the selected period."""
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "100.00", sys_categories["groceries"].id, "2026-11-05")

    data = get_dashboard_data(user_a.id, selected_month="2026-11")

    assert "budget_summary" in data
    summary = data["budget_summary"]
    assert summary["available"] is True
    assert summary["year"] == 2026
    assert summary["month"] == 11
    assert summary["has_budgets"] is True
    assert summary["total_allocated"] == Decimal("400.00")
    assert summary["total_spent"] == Decimal("100.00")
    assert summary["total_remaining"] == Decimal("300.00")
    assert summary["overall_utilization"] == Decimal("25.0")
    assert summary["budget_count"] == 1
    assert "attention_items" in summary
    assert "total_attention_count" in summary


def test_dashboard_data_successful_retrieval_without_budgets(user_a):
    """When a user has no budgets, available is True and has_budgets is False."""
    data = get_dashboard_data(user_a.id, selected_month="2026-11")

    assert "budget_summary" in data
    summary = data["budget_summary"]
    assert summary["available"] is True
    assert summary["has_budgets"] is False
    assert summary["budget_count"] == 0
    assert summary["total_allocated"] == Decimal("0.00")
    assert summary["total_spent"] == Decimal("0.00")
    assert summary["items"] == []


def test_dashboard_data_correct_year_and_month_passed(user_a, sys_categories):
    """Selected month query string propagates exact year and month to budget summary."""
    # Create budget in August 2026
    create_budget(user_a.id, sys_categories["groceries"].id, "350.00", 2026, 8)

    data = get_dashboard_data(user_a.id, selected_month="2026-08")

    assert data["budget_summary"]["year"] == 2026
    assert data["budget_summary"]["month"] == 8
    assert data["budget_summary"]["total_allocated"] == Decimal("350.00")


def test_dashboard_budget_user_isolation(user_a, user_b, sys_categories):
    """User A cannot see User B's budget summary or categories on the dashboard."""
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)
    create_budget(user_b.id, sys_categories["utilities"].id, "200.00", 2026, 11)

    data_a = get_dashboard_data(user_a.id, selected_month="2026-11")
    data_b = get_dashboard_data(user_b.id, selected_month="2026-11")

    # User A summary
    assert data_a["budget_summary"]["total_allocated"] == Decimal("500.00")
    assert len(data_a["budget_summary"]["items"]) == 1
    assert data_a["budget_summary"]["items"][0]["category"].name == "Groceries"

    # User B summary
    assert data_b["budget_summary"]["total_allocated"] == Decimal("200.00")
    assert len(data_b["budget_summary"]["items"]) == 1
    assert data_b["budget_summary"]["items"][0]["category"].name == "Utilities"


def test_dashboard_budget_historical_month_selection(user_a, sys_categories):
    """Historical month selection loads the historical budget records and actual spending."""
    create_budget(user_a.id, sys_categories["groceries"].id, "450.00", 2026, 5)
    create_transaction(user_a.id, "EXPENSE", "150.00", sys_categories["groceries"].id, "2026-05-12")

    data = get_dashboard_data(user_a.id, selected_month="2026-05")

    assert data["budget_summary"]["year"] == 2026
    assert data["budget_summary"]["month"] == 5
    assert data["budget_summary"]["total_allocated"] == Decimal("450.00")
    assert data["budget_summary"]["total_spent"] == Decimal("150.00")
    assert data["budget_summary"]["total_remaining"] == Decimal("300.00")


def test_dashboard_budget_future_month_selection(user_a, sys_categories):
    """Future month selection loads planned future budgets with zero current spending."""
    create_budget(user_a.id, sys_categories["groceries"].id, "600.00", 2027, 1)

    data = get_dashboard_data(user_a.id, selected_month="2027-01")

    assert data["budget_summary"]["year"] == 2027
    assert data["budget_summary"]["month"] == 1
    assert data["budget_summary"]["total_allocated"] == Decimal("600.00")
    assert data["budget_summary"]["total_spent"] == Decimal("0.00")
    assert data["budget_summary"]["total_remaining"] == Decimal("600.00")
    assert data["budget_summary"]["overall_utilization"] == Decimal("0.0")


def test_dashboard_budget_error_resilience(user_a):
    """If get_monthly_budget_summary raises an unexpected exception, available is False and zero data is not faked."""
    with patch("app.services.dashboard_service.get_monthly_budget_summary", side_effect=RuntimeError("DB timeout")):
        data = get_dashboard_data(user_a.id, selected_month="2026-11")

        assert "budget_summary" in data
        summary = data["budget_summary"]
        assert summary["available"] is False
        assert summary["has_budgets"] is False
        assert summary["total_allocated"] is None
        assert summary["total_spent"] == None
        assert summary["total_remaining"] == None
        assert summary["overall_utilization"] == None
        assert summary["items"] == []
        assert summary["attention_items"] == []
        assert summary["total_attention_count"] == 0


# ---------------------------------------------------------------------------
# 2. UI Integration Tests
# ---------------------------------------------------------------------------

def test_dashboard_ui_renders_budget_overview_metrics(client, user_a, sys_categories):
    """Dashboard renders Budget Overview section with 4 KPI cards and formatted monetary values."""
    login_client(client, "usera@example.com", "Password123")

    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)
    create_budget(user_a.id, sys_categories["utilities"].id, "300.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "200.00", sys_categories["groceries"].id, "2026-11-05")

    response = client.get("/dashboard?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Budget Overview Header
    assert "Monthly Budget Overview" in html
    assert "View All Budgets" in html

    # KPI 1: Total Budget ($800.00)
    assert "Total Budget" in html
    assert "$800.00" in html

    # KPI 2: Total Spent ($200.00, positive monetary amount)
    assert "Total Spent" in html
    assert "$200.00" in html

    # KPI 3: Remaining Budget (+$600.00)
    assert "Remaining Budget" in html
    assert "+$600.00" in html

    # KPI 4: Overall Utilization (25.0%)
    assert "Budget Utilization" in html
    assert "25.0%" in html
    assert "2 active budgets" in html


def test_dashboard_ui_overspent_budget_rendering(client, user_a, sys_categories):
    """Overspent budget renders deficit remaining balance (-$X.XX) and >100% utilization."""
    login_client(client, "usera@example.com", "Password123")

    create_budget(user_a.id, sys_categories["groceries"].id, "200.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "250.00", sys_categories["groceries"].id, "2026-11-05")

    response = client.get("/dashboard?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Deficit remaining
    assert "-$50.00" in html
    # Over 100% utilization
    assert "125.0%" in html
    # Overspent badge display
    assert "Budget exceeded" in html
    assert "badge--status-overspent" in html


def test_dashboard_ui_category_alerts_warning_exhausted_overspent(client, user_a, sys_categories):
    """Alerts section displays WARNING, EXHAUSTED, and OVERSPENT categories with status badges."""
    login_client(client, "usera@example.com", "Password123")

    # WARNING (85%)
    create_budget(user_a.id, sys_categories["groceries"].id, "100.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "85.00", sys_categories["groceries"].id, "2026-11-05")

    # EXHAUSTED (100%)
    create_budget(user_a.id, sys_categories["utilities"].id, "100.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "100.00", sys_categories["utilities"].id, "2026-11-06")

    # OVERSPENT (120%)
    create_budget(user_a.id, sys_categories["rent"].id, "500.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "600.00", sys_categories["rent"].id, "2026-11-07")

    response = client.get("/dashboard?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "Category Status &amp; Alerts" in html or "Category Status & Alerts" in html

    # Status displays
    assert "Approaching limit" in html
    assert "badge--status-warning" in html

    assert "Budget fully used" in html
    assert "badge--status-exhausted" in html

    assert "Budget exceeded" in html
    assert "badge--status-overspent" in html

    # Category names
    assert "Groceries" in html
    assert "Utilities" in html
    assert "Housing &amp; Rent" in html or "Housing & Rent" in html


def test_dashboard_ui_normal_budget_positive_message(client, user_a, sys_categories):
    """When all budgets are NORMAL, alerts section shows positive status message."""
    login_client(client, "usera@example.com", "Password123")

    # Normal budget: 40% spent
    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)
    create_transaction(user_a.id, "EXPENSE", "200.00", sys_categories["groceries"].id, "2026-11-05")

    response = client.get("/dashboard?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "Within budget" in html
    assert "All categories are within their spending limits" in html


def test_dashboard_ui_zero_spending_state(client, user_a, sys_categories):
    """When budgets exist but zero expenses are recorded, displays $0.00 spent and full remaining."""
    login_client(client, "usera@example.com", "Password123")

    # Income exists so user has activity, but zero expenses against budget
    create_transaction(user_a.id, "INCOME", "3000.00", sys_categories["salary"].id, "2026-11-01")
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 11)

    response = client.get("/dashboard?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Budget Overview shows $0.00 spent
    assert "$400.00" in html
    assert "$0.00" in html
    assert "+$400.00" in html
    assert "0.0%" in html
    assert "All categories are within their spending limits" in html


def test_dashboard_ui_no_budgets_empty_state(client, user_a, sys_categories):
    """When no budgets exist for selected month, renders empty state with + Create Budget call to action."""
    login_client(client, "usera@example.com", "Password123")

    # Record a transaction so user is active
    create_transaction(user_a.id, "EXPENSE", "50.00", sys_categories["groceries"].id, "2026-11-05")

    response = client.get("/dashboard?month=2026-11")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert "No budgets set for November 2026." in html
    assert "+ Create Budget" in html
    assert 'href="/budgets/new?month=2026-11"' in html
    assert "View All Budgets" in html


def test_dashboard_ui_view_all_budgets_link(client, user_a, sys_categories):
    """'View All Budgets' link navigates to the registered budget listing endpoint."""
    login_client(client, "usera@example.com", "Password123")

    create_budget(user_a.id, sys_categories["groceries"].id, "300.00", 2026, 10)
    create_transaction(user_a.id, "EXPENSE", "50.00", sys_categories["groceries"].id, "2026-10-05")

    response = client.get("/dashboard?month=2026-10")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert 'href="/budgets/?month=2026-10"' in html or 'href="/budgets?month=2026-10"' in html
    assert "View All Budgets" in html


def test_dashboard_ui_user_with_budgets_but_no_transactions_sees_dashboard(client, user_a, sys_categories):
    """A user who created budgets before adding transactions sees the dashboard with Budget Overview."""
    login_client(client, "usera@example.com", "Password123")

    create_budget(user_a.id, sys_categories["groceries"].id, "500.00", 2026, 11)

    response = client.get("/dashboard")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # Dashboard view renders instead of first-time user empty state
    assert "Monthly Budget Overview" in html
    assert "$500.00" in html
    assert "All-Time Net Balance" in html


def test_dashboard_ui_budget_service_exception_shows_unavailable_message(client, user_a, sys_categories):
    """When budget retrieval fails, dashboard shows neutral unavailability message without breaking dashboard."""
    login_client(client, "usera@example.com", "Password123")

    # Add transactions so user has existing activity across dashboard
    create_transaction(user_a.id, "INCOME", "5000.00", sys_categories["salary"].id, "2026-11-01", description="Monthly Salary")
    create_transaction(user_a.id, "EXPENSE", "350.00", sys_categories["groceries"].id, "2026-11-05", description="Weekly Groceries")

    with patch("app.services.dashboard_service.get_monthly_budget_summary", side_effect=RuntimeError("Database failure")):
        response = client.get("/dashboard?month=2026-11")
        assert response.status_code == 200
        html = response.get_data(as_text=True)

        # 1. Shows neutral temporary-unavailability message
        assert "Budget information is temporarily unavailable." in html
        assert "Unable to load budget targets" in html

        # 2. Does NOT show false no-budget empty state
        assert "No budgets set for November 2026." not in html
        assert "+ Create Budget" not in html

        # 3. Keeps links to Budget Management page available
        assert "View All Budgets" in html
        assert "Go to Budget Management" in html

        # 4. Existing dashboard components remain fully functional
        assert "All-Time Net Balance" in html
        assert "+$5000.00" in html
        assert "-$350.00" in html
        assert "+$4650.00" in html
        assert "Weekly Groceries" in html
        assert "Income vs Expense Trend" in html
        assert "Expense by Category" in html


def test_dashboard_ui_distinguishes_unavailable_from_empty_state(client, user_a, sys_categories):
    """Verifies that an actual empty state and an unavailable state are mutually exclusive."""
    login_client(client, "usera@example.com", "Password123")
    create_transaction(user_a.id, "EXPENSE", "75.00", sys_categories["groceries"].id, "2026-11-02")

    # Scenario 1: Actual empty state (successful retrieval, zero budgets configured)
    res_empty = client.get("/dashboard?month=2026-11")
    assert res_empty.status_code == 200
    html_empty = res_empty.get_data(as_text=True)
    assert "No budgets set for November 2026." in html_empty
    assert "+ Create Budget" in html_empty
    assert "Budget information is temporarily unavailable." not in html_empty

    # Scenario 2: Failed retrieval (service error)
    with patch("app.services.dashboard_service.get_monthly_budget_summary", side_effect=Exception("Connection reset")):
        res_error = client.get("/dashboard?month=2026-11")
        assert res_error.status_code == 200
        html_error = res_error.get_data(as_text=True)
        assert "Budget information is temporarily unavailable." in html_error
        assert "No budgets set for November 2026." not in html_error
        assert "+ Create Budget" not in html_error

