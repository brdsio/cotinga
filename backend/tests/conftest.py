from __future__ import annotations

import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ORIGIN = "http://testserver"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "cotinga.db",
        database_key=secrets.token_hex(32),
        allowed_origins=(ORIGIN,),
        cookie_secure=False,
        open_registration=True,
    )


@pytest.fixture
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app, base_url=ORIGIN) as test_client:
        yield test_client


@pytest.fixture
def post_headers() -> dict[str, str]:
    return {"Origin": ORIGIN, "Content-Type": "application/json"}


def register(
    client: TestClient,
    email: str = "ana@example.com",
    name: str = "Ana Lima",
    password: str = "senha-segura",
):
    return client.post(
        "/api/auth/register",
        headers={"Origin": ORIGIN, "Content-Type": "application/json"},
        json={"name": name, "email": email, "password": password},
    )


@pytest.fixture(autouse=True)
def no_group_pause(monkeypatch):
    """The queue's pause between what is held and what was sold is for the
    screen; tests that mix them do not wait for it (its own test sets it)."""
    import app.market.refresh_queue

    monkeypatch.setattr(app.market.refresh_queue, "GROUP_PAUSE", 0.0)
