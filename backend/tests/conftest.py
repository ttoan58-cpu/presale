"""API tests need PostgreSQL. Set PRESALES_TEST_DATABASE_URL to an empty database that may be wiped."""

import os
from pathlib import Path

import pytest

URL = os.environ.get("PRESALES_TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def database():
    if not URL:
        pytest.skip("PRESALES_TEST_DATABASE_URL is not set")
    os.environ["PRESALES_DATABASE_URL"] = URL
    os.environ["PRESALES_COOKIE_SECURE"] = "false"
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    with create_engine(URL).begin() as db:
        db.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    root = Path(__file__).parent.parent
    config = Config(root / "alembic.ini")
    config.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(config, "head")
    command.check(config)  # models and migrations agree


@pytest.fixture
def make_user(database):
    import uuid

    from app.api.auth import hasher
    from app.db import session_factory
    from app.models import User

    def make(role):
        email = f"{role}-{uuid.uuid4().hex[:8]}@example.com"
        with session_factory()() as db:
            db.add(User(email=email, name=f"Người {role}", role=role, password_hash=hasher.hash("mat-khau-thu-nghiem")))
            db.commit()
        return email

    return make


@pytest.fixture
def login(make_user):
    from fastapi.testclient import TestClient

    from app.main import app

    clients = []

    def connect(role="engineer", email=None):
        client = TestClient(app, base_url="http://testserver/api/v1/")
        client.__enter__()
        clients.append(client)
        client.email = email or make_user(role)
        assert client.post("auth/login", json={"email": client.email, "password": "mat-khau-thu-nghiem"}).status_code == 200
        return client

    yield connect
    for client in clients:
        client.__exit__(None, None, None)
