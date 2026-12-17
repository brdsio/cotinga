from __future__ import annotations

import logging
from logging.config import fileConfig

import sqlcipher3
from sqlalchemy import engine_from_config, pool

from alembic import context
from app.config import Settings
from app.models import SQLModel

config = context.config
if config.config_file_name is not None and not logging.getLogger().handlers:
    # The alembic CLI: the file's logging. Under the server, the app's
    # logging (already set up) stands, so its INFO lines are not silenced.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = SQLModel.metadata


def _cli_connection():
    settings = Settings.from_environment()

    def connect():
        connection = sqlcipher3.connect(str(settings.database_path), check_same_thread=False)
        connection.execute(f'''PRAGMA key = "x'{settings.database_key}'"''')
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return connection

    return engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        module=sqlcipher3,
        creator=connect,
        poolclass=pool.NullPool,
    ).connect()


def run_migrations_online() -> None:
    supplied_connection = config.attributes.get("connection")
    if supplied_connection is not None:
        context.configure(
            connection=supplied_connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    from app.migrations import check_foreign_keys

    with _cli_connection() as connection:
        # Keys off while tables are rebuilt, checked before the commit (as in
        # app.migrations.upgrade_database).
        connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_as_batch=True,
        )
        try:
            with context.begin_transaction():
                context.run_migrations()
                check_foreign_keys(connection)
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
            connection.commit()


if context.is_offline_mode():
    raise RuntimeError("Migrações offline não são suportadas com SQLCipher.")

run_migrations_online()
