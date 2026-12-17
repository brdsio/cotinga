import secrets

import keyring
import pytest
from keyring.backend import KeyringBackend

from app import database_key
from app.database_key import configured_key, main, resolve_database_key, stored_key


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.entries = {}

    def get_password(self, service, username):
        return self.entries.get((service, username))

    def set_password(self, service, username, password):
        self.entries[(service, username)] = password

    def delete_password(self, service, username):
        self.entries.pop((service, username), None)


@pytest.fixture(autouse=True)
def vault():
    previous = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())
    yield
    keyring.set_keyring(previous)


def test_configured_key_wins_and_is_not_stored(tmp_path):
    key = secrets.token_hex(32)
    assert resolve_database_key(key, tmp_path / "cotinga.db") == key
    assert stored_key(tmp_path / "cotinga.db") is None


def test_new_database_gets_a_key_kept_per_file(tmp_path):
    first = resolve_database_key("", tmp_path / "a.db")
    assert len(first) == 64 and resolve_database_key("", tmp_path / "a.db") == first
    assert resolve_database_key("", tmp_path / "b.db") != first


def test_existing_database_without_its_key_is_never_given_a_new_one(tmp_path):
    path = tmp_path / "cotinga.db"
    path.write_bytes(b"encrypted")
    with pytest.raises(RuntimeError, match="database_key import"):
        resolve_database_key("", path)
    assert stored_key(path) is None


def test_import_moves_the_configured_key_to_the_vault_and_export_prints_it(tmp_path, monkeypatch, capsys):
    path, key = tmp_path / "cotinga.db", secrets.token_hex(32)
    monkeypatch.setattr(database_key, "_database_path", lambda: path)
    monkeypatch.setenv("COTINGA_DATABASE_KEY", key)
    assert main(["import"]) == 0
    monkeypatch.delenv("COTINGA_DATABASE_KEY")
    path.write_bytes(b"encrypted")
    assert resolve_database_key("", path) == key
    capsys.readouterr()
    assert main(["export"]) == 0 and capsys.readouterr().out.strip() == key
    with pytest.raises(RuntimeError, match="64 caracteres"):
        main(["import", "curta"])


def test_the_variable_wins_over_the_key_file(tmp_path):
    key, other = secrets.token_hex(32), secrets.token_hex(32)
    key_path = tmp_path / "database.key"
    key_path.write_text(other + "\n")
    assert resolve_database_key(key, tmp_path / "cotinga.db", key_path) == key
    assert resolve_database_key("", tmp_path / "cotinga.db", key_path) == other


def test_a_new_database_in_docker_writes_its_key_to_the_file_not_the_vault(tmp_path):
    database, key_path = tmp_path / "cotinga.db", tmp_path / "database.key"
    key = resolve_database_key("", database, key_path)
    assert key_path.read_text().strip() == key and stored_key(database) is None
    database.write_bytes(b"encrypted")
    assert resolve_database_key("", database, key_path) == key


def test_an_existing_database_without_its_key_file_is_never_given_a_new_one(tmp_path):
    database, key_path = tmp_path / "cotinga.db", tmp_path / "database.key"
    database.write_bytes(b"encrypted")
    with pytest.raises(RuntimeError, match="database_key import"):
        resolve_database_key("", database, key_path)
    assert not key_path.exists()

    key_path.write_text("\n")
    with pytest.raises(RuntimeError, match="vazio"):
        resolve_database_key("", database, key_path)


def test_import_and_export_use_the_key_file_when_one_is_named(tmp_path, monkeypatch, capsys):
    path, key_path, key = tmp_path / "cotinga.db", tmp_path / "database.key", secrets.token_hex(32)
    monkeypatch.setattr(database_key, "_database_path", lambda: path)
    monkeypatch.delenv("COTINGA_DATABASE_KEY", raising=False)
    monkeypatch.setenv("COTINGA_DATABASE_KEY_FILE", str(key_path))
    assert configured_key() == ""
    assert main(["import", key.upper()]) == 0 and key_path.read_text().strip() == key
    assert stored_key(path) is None
    capsys.readouterr()
    assert main(["export"]) == 0 and capsys.readouterr().out.strip() == key
