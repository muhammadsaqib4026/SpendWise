"""
Shared pytest fixtures for the SpendWise test suite.

Database strategy for tests
----------------------------
Tests use an in-memory SQLite database (configured in TestingConfig) so
they run with zero external infrastructure — no PostgreSQL server needed.

Known SQLite vs PostgreSQL behavioural differences to be aware of:
  - Type enforcement: PostgreSQL rejects type mismatches strictly; SQLite
    coerces silently (e.g., storing a string in an INTEGER column).
  - Case sensitivity: PostgreSQL string comparisons are case-sensitive by
    default; SQLite ASCII comparisons are case-insensitive.
  - Constraints: PostgreSQL enforces CHECK constraints and foreign-key
    cascades more strictly than SQLite in many configurations.
  - Unsupported features: RETURNING clauses, array types, advisory locks,
    full-text search, and PostgreSQL-specific functions are not available
    in SQLite and must be tested against a real PostgreSQL instance.

Any query that relies on PostgreSQL-specific behaviour must be manually
verified against a real PostgreSQL database before going to production.
"""
import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app import create_app
from app.extensions import db as _db


@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """
    Ensure SQLite enforces foreign-key constraints during test execution.

    SQLite has foreign-key constraints disabled by default for backwards
    compatibility. Enabling PRAGMA foreign_keys=ON ensures ON DELETE RESTRICT
    and CASCADE behaviors are tested accurately.
    """
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


@pytest.fixture()
def app():
    """
    Create and configure a fresh application instance for each test.

    db.create_all() builds the full schema inside the in-memory SQLite
    database before each test, and db.drop_all() tears it down afterwards.
    This guarantees a clean, isolated state for every individual test.
    """
    app = create_app("testing")

    with app.app_context():
        _db.create_all()
        yield app
        _db.drop_all()


@pytest.fixture()
def client(app):
    """Provide a Flask test client for making HTTP requests in tests."""
    return app.test_client()


@pytest.fixture()
def db(app):
    """Expose the database instance for tests that query it directly."""
    return _db
