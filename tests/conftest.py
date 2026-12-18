import pytest

from app.db import InstanceStore


@pytest.fixture
def store(tmp_path):
    return InstanceStore(str(tmp_path / "test.db"))


@pytest.fixture(autouse=True)
def _no_env_password(monkeypatch):
    monkeypatch.delenv("SM_PASSWORD", raising=False)
