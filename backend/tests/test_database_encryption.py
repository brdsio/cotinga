from __future__ import annotations

import secrets
import sqlite3

import pytest
import sqlcipher3
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import ORIGIN, register


def test_database_survives_restart_and_only_opens_with_correct_key(settings):
    first_app = create_app(settings)
    with TestClient(first_app, base_url=ORIGIN) as client:
        assert register(client).status_code == 201
        assert first_app.state.database.cipher_version()

    second_app = create_app(settings)
    with TestClient(second_app, base_url=ORIGIN) as client:
        login = client.post(
            "/api/auth/login",
            headers={"Origin": ORIGIN, "Content-Type": "application/json"},
            json={"email": "ana@example.com", "password": "senha-segura"},
        )
        assert login.status_code == 200
        assert len(client.get("/api/portfolio").json()["accounts"]) == 33

    wrong_settings = Settings(
        database_path=settings.database_path,
        database_key=secrets.token_hex(32),
        allowed_origins=(ORIGIN,),
        cookie_secure=False,
    )
    with (
        pytest.raises(RuntimeError, match="banco criptografado"),
        TestClient(create_app(wrong_settings), base_url=ORIGIN),
    ):
        pass

    wrong_key_connection = sqlcipher3.connect(str(settings.database_path))
    try:
        wrong_key_connection.execute(f'''PRAGMA key = "x'{secrets.token_hex(32)}'"''')
        with pytest.raises(sqlcipher3.DatabaseError):
            wrong_key_connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
    finally:
        wrong_key_connection.close()

    plain_connection = sqlite3.connect(settings.database_path)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            plain_connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
    finally:
        plain_connection.close()


def test_missing_or_malformed_key_fails_before_startup(tmp_path):
    with pytest.raises(RuntimeError, match="64 caracteres"):
        Settings(
            database_path=tmp_path / "db",
            database_key="curta",
            allowed_origins=(ORIGIN,),
        )
