"""Tests for the /health endpoint.

These don't need a real database: FastAPI's `dependency_overrides` lets us swap the
real session for a fake one. This is the same pattern we'll use to test recommendation
endpoints against fixture data later.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from engine.api.main import app
from engine.db.session import get_session


class FakeSession:
    def __init__(self, healthy: bool) -> None:
        self.healthy = healthy

    def execute(self, _statement: object) -> None:
        if not self.healthy:
            raise ConnectionError("database down")


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_reports_ok_when_database_reachable(client: TestClient) -> None:
    app.dependency_overrides[get_session] = lambda: FakeSession(healthy=True)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_reports_unavailable_when_database_down(client: TestClient) -> None:
    app.dependency_overrides[get_session] = lambda: FakeSession(healthy=False)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "unavailable"}
