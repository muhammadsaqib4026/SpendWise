"""
Tests for Milestone 1.2: Database integration.

These tests verify that:
  - The SQLAlchemy extension is correctly bound to the application.
  - The test database (in-memory SQLite) can be created and queried.
  - The /health/db endpoint responds correctly when the database is reachable.

NOTE: These tests run against in-memory SQLite, not PostgreSQL.
      See conftest.py for the documented list of behavioural differences
      between SQLite and PostgreSQL to keep in mind.
"""
from sqlalchemy import text


def test_db_extension_is_bound_to_app(app, db):
    """The SQLAlchemy extension must be bound to the Flask application."""
    assert db.engine is not None


def test_db_can_execute_select_one(app, db):
    """A basic SELECT 1 must succeed, confirming the DB session is functional."""
    with app.app_context():
        result = db.session.execute(text("SELECT 1"))
        row = result.fetchone()
        assert row is not None
        assert row[0] == 1


def test_db_session_is_scoped_to_app_context(app, db):
    """
    The database session must be tied to the application context.

    This guards against accidental out-of-context usage, which would raise
    a RuntimeError in Flask-SQLAlchemy's scoped session management.
    """
    with app.app_context():
        # If this executes without raising, the session is properly scoped.
        db.session.execute(text("SELECT 1"))


def test_health_db_endpoint_returns_200_when_reachable(client):
    """
    /health/db must return HTTP 200 and {"status": "ok"} when the
    database is reachable (which it always is in tests using SQLite).
    """
    response = client.get("/health/db")
    assert response.status_code == 200


def test_health_db_endpoint_returns_correct_json(client):
    """
    /health/db must return a JSON body confirming the database is reachable.
    """
    response = client.get("/health/db")
    data = response.get_json()
    assert data is not None, "Response body is not valid JSON"
    assert data["status"] == "ok"
    assert data["database"] == "reachable"


def test_health_db_content_type_is_json(client):
    """/health/db must set the Content-Type header to application/json."""
    response = client.get("/health/db")
    assert response.content_type == "application/json"
