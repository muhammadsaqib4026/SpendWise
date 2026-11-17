"""
Route and integration tests for Milestone 1.7 — Stage 2: Budget Routes and Blueprint Integration.

Covers:
  1. Authentication & Route Protection:
     - Unauthenticated requests to every budget endpoint redirect to login.
  2. HTTP Method Restrictions:
     - GET requests to POST-only mutating endpoints return 405 Method Not Allowed.
  3. CSRF Protection:
     - Missing CSRF token on POST endpoints returns HTTP 400.
  4. Budget Listing (/budgets):
     - Authenticated user can view budget list for current or selected month.
     - Query parameter ?month=YYYY-MM is correctly passed to service.
     - Invalid month query parameter safely falls back to current month.
     - Multi-tenant data isolation: User B's budgets are not exposed to User A.
  5. Budget Creation (/budgets/new):
     - GET renders form with available categories.
     - Valid POST creates budget and redirects to monthly budget page.
     - Invalid amount (negative, zero, >2 decimals, float) returns HTTP 400.
     - Duplicate category in same month returns HTTP 400.
     - Attempting to budget an INCOME category returns HTTP 400.
     - Attempting to budget a foreign user's category returns HTTP 400.
  6. Budget Editing (/budgets/<id>/edit):
     - GET for owned budget renders edit form.
     - GET for foreign or nonexistent budget returns HTTP 404.
     - Valid POST updates budget and redirects to monthly budget page.
     - Invalid amount on update returns HTTP 400.
     - Changing category to one already budgeted in that month returns HTTP 400.
     - POST for foreign or nonexistent budget returns HTTP 404.
  7. Budget Deletion (/budgets/<id>/delete):
     - POST for owned budget deletes it and redirects.
     - POST for foreign or nonexistent budget returns HTTP 404.
  8. Copy Previous Month (/budgets/copy-previous):
     - Valid POST copies prior month allocations and redirects.
     - Empty source month handles gracefully and redirects.
     - Invalid target period returns HTTP 400.
     - Multi-tenant isolation: copying only duplicates authenticated user's budgets.
"""
from datetime import date
from decimal import Decimal
import re
import pytest

from app.extensions import db
from app.models.category import Category
from app.models.budget import Budget
from app.services.auth_service import register_user
from app.services.budget_service import create_budget, get_budget_by_id


# ---------------------------------------------------------------------------
# Template Mocking for Stage 2
# ---------------------------------------------------------------------------

rendered_templates = []


@pytest.fixture(autouse=True)
def mock_budgets_render_template(monkeypatch):
    """
    Mock render_template exclusively in app.routes.budgets so route integration
    and context arguments can be verified without requiring Stage 3 templates.
    """
    rendered_templates.clear()

    def _mock_render(template_name, **context):
        rendered_templates.append({"template": template_name, "context": context})
        return f"<html><body><!-- Mocked: {template_name} --></body></html>"

    monkeypatch.setattr("app.routes.budgets.render_template", _mock_render)
    yield


# ---------------------------------------------------------------------------
# Test Helpers & Fixtures
# ---------------------------------------------------------------------------

def get_csrf_token(client, path="/dashboard") -> str:
    """Helper to extract CSRF token from rendered HTML form."""
    response = client.get(path)
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.get_data(as_text=True))
    assert match is not None, f"Could not find CSRF token in response from {path}"
    return match.group(1)


def get_unauth_csrf_token(client) -> str:
    """Helper to extract CSRF token from unauthenticated /auth/login page."""
    return get_csrf_token(client, "/auth/login")


def login_client(client, email="usera@example.com", password="Password123"):
    """Helper to authenticate a test client via the login route."""
    token = get_unauth_csrf_token(client)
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
def user_category_b(db, user_b):
    cat = Category(name="Bob Private Expense", type="EXPENSE", user_id=user_b.id)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def budget_a(db, user_a, sys_categories):
    b, _ = create_budget(
        user_id=user_a.id,
        category_id=sys_categories["groceries"].id,
        amount_raw="400.00",
        year=2026,
        month=11,
    )
    return b


# ---------------------------------------------------------------------------
# 1. Route Protection Tests (Unauthenticated -> Redirect to Login)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method,path", [
    ("get", "/budgets"),
    ("get", "/budgets/"),
    ("get", "/budgets/new"),
    ("post", "/budgets/new"),
    ("get", "/budgets/1/edit"),
    ("post", "/budgets/1/edit"),
    ("post", "/budgets/1/delete"),
    ("post", "/budgets/copy-previous"),
])
def test_unauthenticated_access_redirects_to_login(client, method, path):
    """Every budget endpoint must reject unauthenticated requests and redirect to /auth/login."""
    client_method = getattr(client, method)
    if method == "post":
        token = get_unauth_csrf_token(client)
        response = client_method(path, data={"csrf_token": token})
    else:
        response = client_method(path)

    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


# ---------------------------------------------------------------------------
# 2. HTTP Method Restrictions
# ---------------------------------------------------------------------------

def test_delete_and_copy_get_method_not_allowed(client, user_a, budget_a):
    """GET requests to POST-only mutating endpoints return HTTP 405 Method Not Allowed."""
    login_client(client, "usera@example.com", "Password123")

    res_del = client.get(f"/budgets/{budget_a.id}/delete")
    assert res_del.status_code == 405

    res_copy = client.get("/budgets/copy-previous")
    assert res_copy.status_code == 405


# ---------------------------------------------------------------------------
# 3. CSRF Protection on Mutating Endpoints
# ---------------------------------------------------------------------------

def test_post_routes_missing_csrf_returns_400(client, user_a, budget_a, sys_categories):
    """POST /new, /edit, /delete, and /copy-previous without CSRF tokens return HTTP 400."""
    login_client(client, "usera@example.com", "Password123")

    # POST /new without CSRF
    res_new = client.post("/budgets/new", data={
        "category_id": sys_categories["rent"].id,
        "amount": "1200.00",
        "year": "2026",
        "month": "11",
    })
    assert res_new.status_code == 400

    # POST /edit without CSRF
    res_edit = client.post(f"/budgets/{budget_a.id}/edit", data={
        "amount": "500.00",
    })
    assert res_edit.status_code == 400

    # POST /delete without CSRF
    res_del = client.post(f"/budgets/{budget_a.id}/delete")
    assert res_del.status_code == 400

    # POST /copy-previous without CSRF
    res_copy = client.post("/budgets/copy-previous", data={
        "year": "2026",
        "month": "12",
    })
    assert res_copy.status_code == 400


# ---------------------------------------------------------------------------
# 4. Budget Listing (/budgets)
# ---------------------------------------------------------------------------

def test_list_budgets_authenticated_default_month(client, user_a, budget_a):
    """GET /budgets returns HTTP 200 and passes budget summary to the template."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/budgets")
    assert response.status_code == 200

    assert len(rendered_templates) == 1
    assert rendered_templates[0]["template"] == "budgets/list.html"
    context = rendered_templates[0]["context"]
    assert "period" in context
    assert "summary" in context
    assert "available_categories" in context


def test_list_budgets_with_selected_month_param(client, user_a, budget_a):
    """GET /budgets?month=2026-11 correctly passes selected month to period and summary."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/budgets?month=2026-11")
    assert response.status_code == 200

    context = rendered_templates[0]["context"]
    assert context["period"]["month_str"] == "2026-11"
    assert context["period"]["year"] == 2026
    assert context["period"]["month"] == 11
    assert context["summary"]["budget_count"] == 1
    assert context["summary"]["total_allocated"] == Decimal("400.00")


def test_list_budgets_trailing_slash_handling(client, user_a):
    """GET /budgets/ with trailing slash works identically with HTTP 200."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/budgets/")
    assert response.status_code == 200


def test_list_budgets_invalid_month_fallback(client, user_a):
    """GET /budgets?month=invalid safely falls back to current month."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/budgets?month=invalid-format")
    assert response.status_code == 200

    context = rendered_templates[0]["context"]
    today = date.today()
    assert context["period"]["year"] == today.year
    assert context["period"]["month"] == today.month


def test_list_budgets_user_data_isolation(client, user_a, user_b, budget_a):
    """User B accessing /budgets cannot see User A's budget records."""
    login_client(client, "userb@example.com", "Password123")
    response = client.get("/budgets?month=2026-11")
    assert response.status_code == 200

    context = rendered_templates[0]["context"]
    assert context["summary"]["budget_count"] == 0
    assert context["summary"]["total_allocated"] == Decimal("0.00")


# ---------------------------------------------------------------------------
# 5. Budget Creation (/budgets/new)
# ---------------------------------------------------------------------------

def test_new_budget_get_renders_form(client, user_a, sys_categories):
    """GET /budgets/new returns HTTP 200 with available categories."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/budgets/new?month=2026-11")
    assert response.status_code == 200

    assert len(rendered_templates) == 1
    assert rendered_templates[0]["template"] == "budgets/form.html"
    context = rendered_templates[0]["context"]
    assert context["period"]["month_str"] == "2026-11"
    avail_names = [c.name for c in context["available_categories"]]
    assert "Groceries" in avail_names
    assert "Salary" not in avail_names  # Income category excluded


def test_new_budget_post_success(client, user_a, sys_categories):
    """Valid POST /budgets/new delegates to service and redirects to monthly budget ledger."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/new", data={
        "csrf_token": token,
        "category_id": sys_categories["rent"].id,
        "amount": "1250.00",
        "year": "2026",
        "month": "11",
    })

    assert response.status_code == 302
    assert response.headers["Location"].endswith(("/budgets?month=2026-11", "/budgets/?month=2026-11"))

    # Verify persisted in database
    created = Budget.query.filter_by(
        user_id=user_a.id,
        category_id=sys_categories["rent"].id,
        year=2026,
        month=11,
    ).first()
    assert created is not None
    assert created.amount == Decimal("1250.00")


@pytest.mark.parametrize("invalid_amount", [
    "-100.00",
    "0.00",
    "abc",
    "10.555",
    "10.500",
])
def test_new_budget_post_invalid_amount_returns_400(client, user_a, sys_categories, invalid_amount):
    """Invalid monetary amounts produce HTTP 400 with form re-rendered."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/new", data={
        "csrf_token": token,
        "category_id": sys_categories["rent"].id,
        "amount": invalid_amount,
        "year": "2026",
        "month": "11",
    })

    assert response.status_code == 400
    assert len(rendered_templates) == 1
    assert rendered_templates[0]["template"] == "budgets/form.html"
    assert rendered_templates[0]["context"]["form_data"]["amount"] == invalid_amount


def test_new_budget_post_duplicate_returns_400(client, user_a, budget_a, sys_categories):
    """Submitting a budget for an already budgeted category returns HTTP 400."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/new", data={
        "csrf_token": token,
        "category_id": sys_categories["groceries"].id,  # Already budgeted by budget_a
        "amount": "600.00",
        "year": "2026",
        "month": "11",
    })

    assert response.status_code == 400
    assert len(rendered_templates) == 1
    assert rendered_templates[0]["template"] == "budgets/form.html"


def test_new_budget_post_income_category_returns_400(client, user_a, sys_categories):
    """Submitting an INCOME category returns HTTP 400."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/new", data={
        "csrf_token": token,
        "category_id": sys_categories["salary"].id,
        "amount": "5000.00",
        "year": "2026",
        "month": "11",
    })

    assert response.status_code == 400


def test_new_budget_post_foreign_category_returns_400(client, user_a, user_category_b):
    """Submitting another user's private category returns HTTP 400."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/new", data={
        "csrf_token": token,
        "category_id": user_category_b.id,
        "amount": "200.00",
        "year": "2026",
        "month": "11",
    })

    assert response.status_code == 400


# ---------------------------------------------------------------------------
# 6. Budget Editing (/budgets/<id>/edit)
# ---------------------------------------------------------------------------

def test_edit_budget_get_owned(client, user_a, budget_a):
    """GET /budgets/<id>/edit for owned budget returns HTTP 200 with budget in context."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get(f"/budgets/{budget_a.id}/edit")
    assert response.status_code == 200

    assert len(rendered_templates) == 1
    assert rendered_templates[0]["template"] == "budgets/form.html"
    context = rendered_templates[0]["context"]
    assert context["budget"].id == budget_a.id


def test_edit_budget_get_foreign_returns_404(client, user_b, budget_a):
    """User B accessing User A's budget edit route receives HTTP 404."""
    login_client(client, "userb@example.com", "Password123")
    response = client.get(f"/budgets/{budget_a.id}/edit")
    assert response.status_code == 404


def test_edit_budget_get_nonexistent_returns_404(client, user_a):
    """GET /budgets/99999/edit for non-existent ID returns HTTP 404."""
    login_client(client, "usera@example.com", "Password123")
    response = client.get("/budgets/99999/edit")
    assert response.status_code == 404


def test_edit_budget_post_success(client, user_a, budget_a):
    """Valid POST /budgets/<id>/edit updates amount and redirects to monthly budget page."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post(f"/budgets/{budget_a.id}/edit", data={
        "csrf_token": token,
        "amount": "550.00",
    })

    assert response.status_code == 302
    assert response.headers["Location"].endswith(("/budgets?month=2026-11", "/budgets/?month=2026-11"))

    # Verify updated in database
    db.session.refresh(budget_a)
    assert budget_a.amount == Decimal("550.00")
    # Verify month/year are preserved
    assert budget_a.year == 2026
    assert budget_a.month == 11


def test_edit_budget_post_invalid_amount_returns_400(client, user_a, budget_a):
    """Updating with invalid amount returns HTTP 400 and preserves original amount."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post(f"/budgets/{budget_a.id}/edit", data={
        "csrf_token": token,
        "amount": "-50.00",
    })

    assert response.status_code == 400
    db.session.refresh(budget_a)
    assert budget_a.amount == Decimal("400.00")


def test_edit_budget_post_duplicate_category_conflict_returns_400(client, user_a, budget_a, sys_categories):
    """Updating a budget to a category already budgeted in that month returns HTTP 400."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    # Create second budget for Rent
    b_rent, _ = create_budget(user_a.id, sys_categories["rent"].id, "1000.00", 2026, 11)

    # Attempt to change b_rent's category to Groceries (already owned by budget_a)
    response = client.post(f"/budgets/{b_rent.id}/edit", data={
        "csrf_token": token,
        "amount": "1000.00",
        "category_id": sys_categories["groceries"].id,
    })

    assert response.status_code == 400


def test_edit_budget_post_foreign_returns_404(client, user_b, budget_a):
    """User B attempting to update User A's budget receives HTTP 404."""
    login_client(client, "userb@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post(f"/budgets/{budget_a.id}/edit", data={
        "csrf_token": token,
        "amount": "999.00",
    })

    assert response.status_code == 404
    db.session.refresh(budget_a)
    assert budget_a.amount == Decimal("400.00")


# ---------------------------------------------------------------------------
# 7. Budget Deletion (/budgets/<id>/delete)
# ---------------------------------------------------------------------------

def test_delete_budget_post_owned(client, user_a, budget_a):
    """POST /budgets/<id>/delete deletes the budget and redirects to monthly budget page."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post(f"/budgets/{budget_a.id}/delete", data={
        "csrf_token": token,
    })

    assert response.status_code == 302
    assert response.headers["Location"].endswith(("/budgets?month=2026-11", "/budgets/?month=2026-11"))

    # Verify deleted from DB
    assert get_budget_by_id(budget_a.id, user_a.id) is None


def test_delete_budget_post_foreign_returns_404(client, user_a, user_b, budget_a):
    """User B attempting to delete User A's budget receives HTTP 404 and budget remains."""
    login_client(client, "userb@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post(f"/budgets/{budget_a.id}/delete", data={
        "csrf_token": token,
    })

    assert response.status_code == 404
    assert get_budget_by_id(budget_a.id, user_a.id) is not None


def test_delete_budget_post_nonexistent_returns_404(client, user_a):
    """POST /budgets/99999/delete for non-existent ID returns HTTP 404."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/99999/delete", data={
        "csrf_token": token,
    })
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 8. Copy Previous Month (/budgets/copy-previous)
# ---------------------------------------------------------------------------

def test_copy_previous_month_success(client, user_a, sys_categories):
    """Valid POST /budgets/copy-previous copies prior month budgets and redirects."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    # Seed budgets in October 2026
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 10)
    create_budget(user_a.id, sys_categories["rent"].id, "1200.00", 2026, 10)

    # Copy into November 2026
    response = client.post("/budgets/copy-previous", data={
        "csrf_token": token,
        "year": "2026",
        "month": "11",
    })

    assert response.status_code == 302
    assert response.headers["Location"].endswith(("/budgets?month=2026-11", "/budgets/?month=2026-11"))

    # Verify budgets copied into November
    nov_b = Budget.query.filter_by(user_id=user_a.id, year=2026, month=11).all()
    assert len(nov_b) == 2


def test_copy_previous_month_with_month_str(client, user_a, sys_categories):
    """POST /budgets/copy-previous with month_str parameter parses and copies."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 10)

    response = client.post("/budgets/copy-previous", data={
        "csrf_token": token,
        "month_str": "2026-11",
    })

    assert response.status_code == 302
    assert response.headers["Location"].endswith(("/budgets?month=2026-11", "/budgets/?month=2026-11"))

    nov_b = Budget.query.filter_by(user_id=user_a.id, year=2026, month=11).all()
    assert len(nov_b) == 1


def test_copy_previous_month_empty_source(client, user_a):
    """When prior month has zero budgets, copy-previous handles gracefully and redirects."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/copy-previous", data={
        "csrf_token": token,
        "year": "2026",
        "month": "11",
    })

    assert response.status_code == 302
    assert response.headers["Location"].endswith(("/budgets?month=2026-11", "/budgets/?month=2026-11"))


def test_copy_previous_month_invalid_period(client, user_a):
    """Invalid target year/month parameters return HTTP 400."""
    login_client(client, "usera@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/copy-previous", data={
        "csrf_token": token,
        "year": "2026",
        "month": "bad-month",
    })

    assert response.status_code == 400


def test_copy_previous_month_user_isolation(client, user_a, user_b, sys_categories):
    """User B triggering copy-previous does not copy or touch User A's budgets."""
    # User A has budget in October
    create_budget(user_a.id, sys_categories["groceries"].id, "400.00", 2026, 10)

    # User B logs in (has no budgets in October)
    login_client(client, "userb@example.com", "Password123")
    token = get_csrf_token(client, "/dashboard")

    response = client.post("/budgets/copy-previous", data={
        "csrf_token": token,
        "year": "2026",
        "month": "11",
    })

    assert response.status_code == 302
    # User B still has 0 budgets in November
    user_b_nov = Budget.query.filter_by(user_id=user_b.id, year=2026, month=11).all()
    assert len(user_b_nov) == 0
