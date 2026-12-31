import pytest
from fastapi.testclient import TestClient

from queueforge.main import create_app


@pytest.fixture
def client(monkeypatch):
    from queueforge.config import Settings

    monkeypatch.setattr("queueforge.main.get_settings", lambda: Settings(database_url=None))
    with TestClient(create_app()) as test_client:
        yield test_client
