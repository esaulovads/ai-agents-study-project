import pytest

from app.agent.db import reset_db


@pytest.fixture
def db_path(tmp_path):
    """A fresh shop database for every test (the agent mutates data)."""
    path = tmp_path / "shop.db"
    reset_db(path)
    return str(path)
