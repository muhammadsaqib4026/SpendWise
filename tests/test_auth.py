"""
Automated test suite for Milestone 1.4: Authentication System.

Covers:
  - User password hashing and verification
  - User loader safety (invalid and valid IDs)
  - Safe redirect URL validation
  - User registration (valid, validation failures, duplicate email, IntegrityError rollback)
  - User login (valid, invalid credentials, generic error, open redirect mitigation)
  - Session state and CSRF token protection
  - Logout (POST-only enforcement and CSRF protection)
  - Route protection (@login_required)
"""
import re
import pytest
from flask import url_for
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from unittest.mock import patch

from app.extensions import db, load_user
from app.models.user import User
from app.services.auth_service import (
    authenticate_user,
    is_safe_redirect_url,
    register_user,
)


def get_csrf_token(client, path="/auth/login") -> str:
    """Helper to extract CSRF token from rendered HTML form."""
    response = client.get(path)
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.get_data(as_text=True))
    assert match is not None, f"Could not find CSRF token in response from {path}"
    return match.group(1)


# ---------------------------------------------------------------------------
# 1. Password Hashing & Model Security Tests
# ---------------------------------------------------------------------------

def test_user_password_hashing(app):
    """User.set_password must hash with salt; plain text must not be stored."""
    with app.app_context():
        user = User(username="charlie", email="charlie@example.com")
        user.set_password("CorrectHorseBatteryStaple123")

        assert user.password_hash != "CorrectHorseBatteryStaple123"
        assert len(user.password_hash) > 20
        assert user.check_password("CorrectHorseBatteryStaple123") is True
        assert user.check_password("WrongPassword") is False
        assert user.check_password("") is False


def test_user_set_password_empty_raises(app):
    """set_password must reject empty passwords."""
    with app.app_context():
        user = User(username="charlie", email="charlie@example.com")
        with pytest.raises(ValueError, match="must not be empty"):
            user.set_password("")


# ---------------------------------------------------------------------------
# 2. Flask-Login User Loader Safety
# ---------------------------------------------------------------------------

def test_user_loader_handles_valid_and_invalid_ids(app, db):
    """user_loader must return User for valid ID, and None for invalid/malformed IDs."""
    with app.app_context():
        user = User(username="loader_test", email="loader@example.com")
        user.set_password("password123")
        db.session.add(user)
        db.session.commit()
        user_id = user.id

        # Valid numeric string
        loaded = load_user(str(user_id))
        assert loaded is not None
        assert loaded.id == user_id

        # Nonexistent integer ID
        assert load_user("999999") is None

        # Malformed / non-numeric string
        assert load_user("not-an-int") is None
        assert load_user("") is None
        assert load_user(None) is None


# ---------------------------------------------------------------------------
# 3. Safe Redirect Validation Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("target,expected", [
    ("/dashboard", True),
    ("/auth/login", True),
    ("/account/settings?view=compact", True),
    (None, False),
    ("", False),
    ("https://evil.com", False),
    ("http://evil.com/dashboard", False),
    ("//evil.com", False),
    ("/\\evil.com", False),
    ("javascript:alert(1)", False),
])
def test_is_safe_redirect_url(target, expected):
    """is_safe_redirect_url must allow safe relative paths and reject external/malicious targets."""
    assert is_safe_redirect_url(target) is expected


# ---------------------------------------------------------------------------
# 4. Registration Service & Route Tests
# ---------------------------------------------------------------------------

def test_register_user_service_success(app, db):
    """Service registers user, normalizes email to lowercase, and hashes password."""
    with app.app_context():
        user, error = register_user("dana_v", "  DANA@Example.COM  ", "SecurePassword123")
        assert error is None
        assert user is not None
        assert user.email == "dana@example.com"
        assert user.username == "dana_v"
        assert user.check_password("SecurePassword123") is True


def test_register_user_service_validation_failures(app):
    """Service rejects invalid inputs with descriptive error messages."""
    with app.app_context():
        # Missing fields
        _, err = register_user("", "test@example.com", "pass12345")
        assert "All fields" in err

        # Short username
        _, err = register_user("ab", "test@example.com", "pass12345")
        assert "Username must be between" in err

        # Invalid email
        _, err = register_user("valid_user", "notanemail", "pass12345")
        assert "valid email" in err

        # Short password
        _, err = register_user("valid_user", "test@example.com", "short")
        assert "at least 8 characters" in err


def test_register_user_duplicate_email_precheck(app, db):
    """Service blocks duplicate email during pre-check."""
    with app.app_context():
        u1, _ = register_user("first", "dup@example.com", "Password123")
        assert u1 is not None

        u2, err = register_user("second", "DUP@example.com", "Password123")
        assert u2 is None
        assert "already exists" in err


def test_register_user_integrity_error_rollback(app, db):
    """Concurrent duplicate registration catching IntegrityError rolls back safely."""
    with app.app_context():
        with patch.object(db.session, "commit", side_effect=IntegrityError("stmt", "params", "orig")):
            user, err = register_user("racer", "race@example.com", "Password123")
            assert user is None
            assert "already exists" in err


def test_register_route_missing_csrf_fails(client):
    """POST /auth/register without CSRF token must be rejected with HTTP 400."""
    response = client.post("/auth/register", data={
        "username": "nocsrf",
        "email": "nocsrf@example.com",
        "password": "Password123",
    })
    assert response.status_code == 400


def test_register_route_success(client, db):
    """POST /auth/register with valid CSRF token creates user and redirects to login."""
    token = get_csrf_token(client, "/auth/register")
    response = client.post("/auth/register", data={
        "csrf_token": token,
        "username": "newuser",
        "email": "newuser@example.com",
        "password": "SuperSecretPassword1",
    }, follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/auth/login")

    # Verify user exists in database
    with client.application.app_context():
        created = User.query.filter_by(email="newuser@example.com").first()
        assert created is not None
        assert created.username == "newuser"


# ---------------------------------------------------------------------------
# 5. Login Service & Route Tests
# ---------------------------------------------------------------------------

def test_authenticate_user_success(app, db):
    """Service returns user upon valid email and password."""
    with app.app_context():
        register_user("evan", "evan@example.com", "MyPassword123")
        user, err = authenticate_user("EVAN@example.com", "MyPassword123")
        assert err is None
        assert user is not None
        assert user.username == "evan"


def test_authenticate_user_generic_error(app, db):
    """Service returns identical generic error for wrong password and nonexistent email."""
    with app.app_context():
        register_user("fiona", "fiona@example.com", "FionaPassword123")

        # Wrong password
        u1, err1 = authenticate_user("fiona@example.com", "WrongPassword")
        assert u1 is None
        assert err1 == "Invalid email or password."

        # Nonexistent email
        u2, err2 = authenticate_user("nobody@example.com", "FionaPassword123")
        assert u2 is None
        assert err2 == "Invalid email or password."


def test_login_route_missing_csrf_fails(client):
    """POST /auth/login without CSRF token must be rejected with HTTP 400."""
    response = client.post("/auth/login", data={
        "email": "test@example.com",
        "password": "Password123",
    })
    assert response.status_code == 400


def test_login_route_success(client, db):
    """POST /auth/login with valid credentials establishes session and redirects."""
    # Register user first
    with client.application.app_context():
        register_user("george", "george@example.com", "Password123")

    token = get_csrf_token(client, "/auth/login")
    response = client.post("/auth/login", data={
        "csrf_token": token,
        "email": "george@example.com",
        "password": "Password123",
    }, follow_redirects=True)

    assert response.status_code == 200
    assert "Hello, george" in response.get_data(as_text=True)


def test_login_route_invalid_credentials_returns_401(client, db):
    """POST /auth/login with invalid password returns HTTP 401 with generic error."""
    token = get_csrf_token(client, "/auth/login")
    response = client.post("/auth/login", data={
        "csrf_token": token,
        "email": "nonexistent@example.com",
        "password": "Password123",
    })

    assert response.status_code == 401
    assert "Invalid email or password." in response.get_data(as_text=True)


def test_login_open_redirect_mitigation(client, db):
    """Unsafe 'next' parameter must be ignored and fallback to /dashboard."""
    with client.application.app_context():
        register_user("hannah", "hannah@example.com", "Password123")

    token = get_csrf_token(client, "/auth/login?next=https://attacker.com/steal")
    response = client.post("/auth/login?next=https://attacker.com/steal", data={
        "csrf_token": token,
        "email": "hannah@example.com",
        "password": "Password123",
    }, follow_redirects=False)

    assert response.status_code == 302
    # Must redirect to safe local /dashboard, not attacker.com
    assert response.headers["Location"].endswith("/dashboard")


# ---------------------------------------------------------------------------
# 6. Logout Tests
# ---------------------------------------------------------------------------

def test_logout_get_method_not_allowed(client):
    """GET /auth/logout must return 405 Method Not Allowed (POST-only)."""
    response = client.get("/auth/logout")
    assert response.status_code == 405


def test_logout_post_missing_csrf_fails(client, db):
    """POST /auth/logout without CSRF token must return 400 Bad Request."""
    response = client.post("/auth/logout")
    assert response.status_code == 400


def test_logout_success(client, db):
    """POST /auth/logout with valid CSRF clears session and redirects to login."""
    with client.application.app_context():
        register_user("ian", "ian@example.com", "Password123")

    # Log in
    token = get_csrf_token(client, "/auth/login")
    client.post("/auth/login", data={
        "csrf_token": token,
        "email": "ian@example.com",
        "password": "Password123",
    })

    # Access protected page while logged in
    dash_resp = client.get("/dashboard")
    assert dash_resp.status_code == 200
    assert "Hello, ian" in dash_resp.get_data(as_text=True)

    # Extract new CSRF token for logout from the dashboard page
    logout_token = get_csrf_token(client, "/dashboard")

    # Logout
    logout_resp = client.post("/auth/logout", data={"csrf_token": logout_token}, follow_redirects=False)
    assert logout_resp.status_code == 302
    assert logout_resp.headers["Location"].endswith("/auth/login")

    # Dashboard should now be protected
    subsequent_resp = client.get("/dashboard")
    assert subsequent_resp.status_code == 302
    assert "/auth/login" in subsequent_resp.headers["Location"]


# ---------------------------------------------------------------------------
# 7. Route Protection Tests (@login_required)
# ---------------------------------------------------------------------------

def test_dashboard_unauthenticated_redirects_to_login(client):
    """Unauthenticated access to /dashboard must redirect to /auth/login with next param."""
    response = client.get("/dashboard")
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]
    assert "next=%2Fdashboard" in response.headers["Location"]


def test_already_authenticated_user_redirects_from_login_and_register(client, db):
    """Authenticated users visiting /auth/login or /auth/register are redirected to /dashboard."""
    with client.application.app_context():
        register_user("jack", "jack@example.com", "Password123")

    token = get_csrf_token(client, "/auth/login")
    client.post("/auth/login", data={
        "csrf_token": token,
        "email": "jack@example.com",
        "password": "Password123",
    })

    login_page = client.get("/auth/login")
    assert login_page.status_code == 302
    assert login_page.headers["Location"].endswith("/dashboard")

    reg_page = client.get("/auth/register")
    assert reg_page.status_code == 302
    assert reg_page.headers["Location"].endswith("/dashboard")
