from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from sqlalchemy.engine import Engine

from alembic import command


def _config(connection) -> Config:
    backend_root = Path(__file__).resolve().parents[1]
    config = Config(backend_root / "alembic.ini")
    config.attributes["connection"] = connection
    return config


def check_foreign_keys(connection) -> None:
    """Every key valid, before the migrations commit."""
    broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    if broken:
        raise RuntimeError(f"Chaves estrangeiras inválidas depois das migrações: {broken[:5]}")


def upgrade_database(engine: Engine) -> None:
    """Atualiza o banco até a revisão Alembic mais recente.

    SQLite changes a column by rebuilding its table (copy, drop, rename),
    which fails while other tables point at it. As SQLite prescribes, foreign
    keys go off for the migrations (outside a transaction: the only place the
    pragma takes effect) and every key is checked before the commit.
    """
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
        connection.commit()
        try:
            with connection.begin():
                command.upgrade(_config(connection), "head")
                check_foreign_keys(connection)
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
            connection.commit()
