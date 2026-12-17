import pytest

from app.db import InstanceStore


@pytest.fixture
def store(tmp_path):
    return InstanceStore(str(tmp_path / "test.db"))
