"""
Tests for the health-check endpoint.
"""


def test_health_check_returns_200(client):
    """The /health endpoint must respond with HTTP 200."""
    response = client.get("/health")
    assert response.status_code == 200


def test_health_check_returns_json_status_ok(client):
    """The /health endpoint must return {"status": "ok"} as JSON."""
    response = client.get("/health")
    data = response.get_json()
    assert data is not None, "Response body is not valid JSON"
    assert data["status"] == "ok"


def test_health_check_content_type_is_json(client):
    """The /health endpoint must set the Content-Type header to application/json."""
    response = client.get("/health")
    assert response.content_type == "application/json"
