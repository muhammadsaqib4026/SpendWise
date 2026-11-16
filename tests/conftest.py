"""
Shared pytest fixtures for the SpendWise test suite.

The test client is built from a dedicated TestingConfig instance so that
each test run is fully isolated from the development environment.
"""
import pytest

from app import create_app


@pytest.fixture()
def app():
    """Create and configure a fresh application instance for each test."""
    app = create_app("testing")
    yield app


@pytest.fixture()
def client(app):
    """Provide a Flask test client for making HTTP requests in tests."""
    return app.test_client()
