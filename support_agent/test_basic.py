from app import server
from app.database import init_db


def test_server_imports():
    assert server is not None


def test_database_initializes():
    init_db()
    assert True
