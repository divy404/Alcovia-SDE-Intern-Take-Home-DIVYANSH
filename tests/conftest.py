from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.store import DataStore


@pytest.fixture()
def store(tmp_path: Path) -> DataStore:
    """Isolated DataStore writing actions_log.jsonl to pytest's temp directory."""
    return DataStore(actions_log_path=tmp_path / "actions_log.jsonl")


@pytest.fixture()
def client(store: DataStore) -> TestClient:
    """FastAPI TestClient backed by the isolated DataStore."""
    return TestClient(create_app(store))

