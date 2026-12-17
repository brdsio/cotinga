from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import sqlcipher3
from sqlalchemy.engine import Engine
from sqlalchemy.pool import QueuePool
from sqlmodel import Session, create_engine

from . import models  # noqa: F401  # registra as tabelas no metadata do SQLModel
from .config import Settings
from .migrations import upgrade_database


class Database:
    def __init__(self, settings: Settings) -> None:
        self._path = Path(settings.database_path)
        self._key = settings.database_key
        self._engine: Engine | None = None

    def _connect(self):
        # Sincronizações, a fila de documentos e as requisições gravam em
        # threads diferentes: quem encontra o banco ocupado espera a vez.
        connection = sqlcipher3.connect(str(self._path), check_same_thread=False, timeout=60)
        try:
            # A chave deve ser a primeira operação feita no arquivo.
            connection.execute(f'''PRAGMA key = "x'{self._key}'"''')
            cipher_version = connection.execute("PRAGMA cipher_version").fetchone()
            if not cipher_version or not cipher_version[0]:
                raise RuntimeError("O driver sqlcipher3 carregado não oferece suporte ao SQLCipher.")
            connection.execute("PRAGMA foreign_keys = ON")
            foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()
            if not foreign_keys or foreign_keys[0] != 1:
                raise RuntimeError("Não foi possível habilitar as chaves estrangeiras.")
            # Em arquivo existente, esta leitura falha antes de qualquer escrita se a
            # chave estiver incorreta ou se o arquivo for SQLite sem criptografia.
            connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
            # WAL: leituras não bloqueiam a gravação nem são bloqueadas por ela.
            connection.execute("PRAGMA journal_mode = WAL").fetchone()
            return connection
        except Exception:
            connection.close()
            raise

    def initialize(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            probe = self._connect()
            probe.close()
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(
                "Não foi possível abrir o banco criptografado. Verifique se a chave "
                "(cofre do sistema ou COTINGA_DATABASE_KEY) é a usada na criação do arquivo e se "
                "o driver SQLCipher está instalado. O arquivo foi preservado."
            ) from exc

        self._engine = create_engine(
            "sqlite://",
            module=sqlcipher3,
            creator=self._connect,
            # sqlite:// otherwise selects SingletonThreadPool, which closes
            # live connections when FastAPI/background jobs use more threads
            # than its pool size. This is a file database, not an in-memory DB.
            poolclass=QueuePool,
            pool_pre_ping=True,
        )
        upgrade_database(self._engine)

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            raise RuntimeError("O banco ainda não foi inicializado.")
        return self._engine

    @contextmanager
    def session(self) -> Iterator[Session]:
        with Session(self.engine) as session:
            yield session

    def dispose(self) -> None:
        if self._engine is not None:
            self._engine.dispose()

    def cipher_version(self) -> str:
        connection = self._connect()
        try:
            row = connection.execute("PRAGMA cipher_version").fetchone()
            return str(row[0])
        finally:
            connection.close()
