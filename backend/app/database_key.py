"""Where the SQLCipher key lives.

By default the key stays in the operating system's credential store (Windows
Credential Manager, macOS Keychain, Secret Service on Linux), one entry per
database file, so copying the project folder never carries the key along.
``COTINGA_DATABASE_KEY`` still wins when set, for servers.
``COTINGA_DATABASE_KEY_FILE`` names a file that holds the key instead, for
Docker, where there is no credential store: a new database writes its new key
there, in a volume apart from the database's.

    uv run python -m app.database_key status
    uv run python -m app.database_key export
    uv run python -m app.database_key import [KEY]

Without the key the database cannot be read: export it and keep a copy
somewhere safe before reinstalling the system or moving machines.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
from pathlib import Path

SERVICE = "cotinga"
ENVIRONMENT_VARIABLE = "COTINGA_DATABASE_KEY"
FILE_VARIABLE = "COTINGA_DATABASE_KEY_FILE"
_KEY = re.compile(r"^[0-9a-fA-F]{64}$")


def configured_key() -> str:
    """The key set in the environment, which wins over any other."""
    return os.getenv(ENVIRONMENT_VARIABLE, "").strip()


def key_file() -> Path | None:
    """The file named to hold the key, in place of the credential store."""
    value = os.getenv(FILE_VARIABLE, "").strip()
    return Path(value) if value else None


def read_key_file(path: Path) -> str | None:
    """The key in the file; None when there is no file yet."""
    try:
        key = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RuntimeError(f"Não foi possível ler a chave do banco em {path} ({FILE_VARIABLE}).") from exc
    if not key:
        raise RuntimeError(f"O arquivo {path} ({FILE_VARIABLE}) está vazio.")
    return key


def write_key_file(path: Path, key: str) -> None:
    if not _KEY.fullmatch(key):
        raise RuntimeError("A chave deve conter exatamente 64 caracteres hexadecimais (32 bytes).")
    try:
        path.write_text(key.lower() + "\n", encoding="utf-8")
        path.chmod(0o600)
    except OSError as exc:
        raise RuntimeError(f"Não foi possível gravar a chave do banco em {path} ({FILE_VARIABLE}).") from exc


def _entry(database_path: Path) -> str:
    return str(Path(database_path).resolve())


def _store():
    import keyring

    return keyring


def stored_key(database_path: Path) -> str | None:
    import keyring.errors

    try:
        return _store().get_password(SERVICE, _entry(database_path))
    except keyring.errors.KeyringError as exc:
        raise RuntimeError(
            "Não foi possível acessar o cofre de credenciais do sistema. Defina "
            f"{ENVIRONMENT_VARIABLE} no ambiente ou em backend/.env."
        ) from exc


def store_key(database_path: Path, key: str) -> None:
    import keyring.errors

    if not _KEY.fullmatch(key):
        raise RuntimeError("A chave deve conter exatamente 64 caracteres hexadecimais (32 bytes).")
    try:
        _store().set_password(SERVICE, _entry(database_path), key.lower())
    except keyring.errors.KeyringError as exc:
        raise RuntimeError(
            "Não foi possível gravar no cofre de credenciais do sistema. Defina "
            f"{ENVIRONMENT_VARIABLE} no ambiente ou em backend/.env."
        ) from exc


def resolve_database_key(configured: str, database_path: Path, key_path: Path | None = None) -> str:
    """The configured key; else the one in the key file or the credential store.

    A new database gets a new key, kept where the old one was looked for: the
    file, when one is named, never the credential store a container lacks.
    """
    if configured:
        return configured
    key = read_key_file(key_path) if key_path else stored_key(database_path)
    if key:
        return key
    if Path(database_path).exists():
        # A fresh key would never open this file; refuse instead of guessing.
        where = f"em {key_path}" if key_path else f"no cofre do sistema nem em {ENVIRONMENT_VARIABLE}"
        raise RuntimeError(
            f"O banco {database_path} já existe, mas a chave dele não está {where}. "
            "Restaure a chave com: python -m app.database_key import <chave>"
        )
    key = secrets.token_hex(32)
    if key_path:
        write_key_file(key_path, key)
    else:
        store_key(database_path, key)
    return key


def _database_path() -> Path:
    from dotenv import load_dotenv

    from .config import _BACKEND_ROOT, database_path_from_environment

    load_dotenv(_BACKEND_ROOT / ".env")
    return database_path_from_environment()


def main(arguments: list[str]) -> int:
    command = arguments[0] if arguments else "status"
    path = _database_path()
    configured = configured_key()
    key_path = key_file()
    where = f"Arquivo {key_path}" if key_path else "Cofre do sistema"
    saved = read_key_file(key_path) if key_path else stored_key(path)
    if command == "status":
        print(f"Banco: {path} ({'existe' if path.exists() else 'ainda não criado'})")
        print(f"{ENVIRONMENT_VARIABLE}: {'definida (tem prioridade)' if configured else 'não definida'}")
        print(f"{where}: {'chave guardada' if saved else 'sem chave para este banco'}")
        return 0
    if command == "export":
        key = configured or saved
        if not key:
            print("Não há chave para este banco.", file=sys.stderr)
            return 1
        print(key)
        return 0
    if command == "import":
        key = arguments[1].strip() if len(arguments) > 1 else configured
        if not key:
            print(f"Informe a chave ou defina {ENVIRONMENT_VARIABLE}.", file=sys.stderr)
            return 1
        if key_path:
            write_key_file(key_path, key)
            print(f"Chave guardada em {key_path} para este banco.")
        else:
            store_key(path, key)
            print("Chave guardada no cofre do sistema para este banco.")
        if configured:
            print(
                f"Agora remova {ENVIRONMENT_VARIABLE} de backend/.env; enquanto estiver definida, ela tem prioridade."
            )
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc
