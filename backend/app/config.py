from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

_RAW_KEY_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")
_BACKEND_ROOT = Path(__file__).resolve().parents[1]


def load_environment() -> None:
    """The variables of ``backend/.env``, under the ones already set."""
    load_dotenv(_BACKEND_ROOT / ".env")


def database_path_from_environment() -> Path:
    database_path = Path(os.getenv("COTINGA_DATABASE_PATH", "./data/cotinga.db"))
    if not database_path.is_absolute():
        database_path = (_BACKEND_ROOT / database_path).resolve()
    return database_path


@dataclass(frozen=True, slots=True)
class Settings:
    database_path: Path
    database_key: str
    allowed_origins: tuple[str, ...]
    session_ttl_seconds: int = 60 * 60 * 24 * 30
    cookie_secure: bool | None = None
    market_data_sync_enabled: bool = False
    # Closed by default: only the first account can be created.
    open_registration: bool = False
    # The background jobs wait this long for the first screen before starting.
    startup_wait_seconds: float = 30.0
    # Ask GitHub for the latest release, for the menu's notice.
    update_check_enabled: bool = False
    # Running in the Docker image: the notice says how to update there.
    docker: bool = False

    def __post_init__(self) -> None:
        if not _RAW_KEY_PATTERN.fullmatch(self.database_key):
            raise RuntimeError("COTINGA_DATABASE_KEY deve conter exatamente 64 caracteres hexadecimais (32 bytes).")
        if not self.allowed_origins:
            raise RuntimeError("COTINGA_ALLOWED_ORIGINS não pode ficar vazio.")
        if self.session_ttl_seconds <= 0:
            raise RuntimeError("A duração da sessão deve ser positiva.")

    @classmethod
    def from_environment(cls) -> Settings:
        load_environment()

        from .database_key import configured_key, key_file, resolve_database_key

        database_path = database_path_from_environment()
        # Without the variable or the file, the key comes from the system credential store.
        database_key = resolve_database_key(configured_key(), database_path, key_file())

        origins = tuple(
            origin.strip().rstrip("/")
            for origin in os.getenv(
                "COTINGA_ALLOWED_ORIGINS",
                "http://localhost:3000,http://127.0.0.1:3000",
            ).split(",")
            if origin.strip()
        )

        secure_value = os.getenv("COTINGA_COOKIE_SECURE", "auto").strip().lower()
        if secure_value == "auto":
            cookie_secure = None
        elif secure_value in {"1", "true", "yes"}:
            cookie_secure = True
        elif secure_value in {"0", "false", "no"}:
            cookie_secure = False
        else:
            raise RuntimeError("COTINGA_COOKIE_SECURE deve ser auto, true ou false.")

        return cls(
            database_path=database_path,
            database_key=database_key.lower(),
            allowed_origins=origins,
            cookie_secure=cookie_secure,
            open_registration=os.getenv("COTINGA_OPEN_REGISTRATION", "false").strip().lower() in {"1", "true", "yes"},
            market_data_sync_enabled=os.getenv("COTINGA_MARKET_DATA_SYNC", "true").strip().lower()
            not in {"0", "false", "no"},
            update_check_enabled=os.getenv("COTINGA_UPDATE_CHECK", "true").strip().lower() not in {"0", "false", "no"},
            docker=os.getenv("COTINGA_DOCKER", "").strip().lower() in {"1", "true", "yes"},
        )
