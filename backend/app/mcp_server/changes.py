"""Prepare, show, confirm: how a conversation changes the portfolio.

A change is rehearsed with the same service the screens use, inside a
transaction that is undone: what it would save, checks included, comes back
with a ``change_id``. Confirming runs it again and keeps it only when the
outcome is the one shown.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.engine import Connection
from sqlmodel import Session

from ..database import Database
from ..market.data import queue_sync
from ..models import BANK_MARKET, Instrument
from ..schemas import McpChange, McpConfirmation
from .failures import tool_errors

# Prepared and not confirmed: the oldest ones give way.
PENDING_LIMIT = 500
# What the database decides when it saves: never compared nor shown before.
ASSIGNED = ("id", "instrument_id", "created_at")


@dataclass(slots=True)
class Outcome:
    """What a change did: the records before and after, in JSON."""

    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    # The position left in the investment; None when closed or not one.
    position: dict[str, Any] | None = None
    warnings: tuple[str, ...] = ()
    # Whose prices the app has to fetch.
    instruments: tuple[int, ...] = ()


Apply = Callable[[Session], Outcome]


@dataclass(slots=True)
class Prepared:
    summary: str
    apply: Apply
    shown: dict[str, Any] | None
    confirmation: McpConfirmation | None = None


def without_assigned(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if record is None:
        return None
    return {name: value for name, value in record.items() if name not in ASSIGNED}


@contextmanager
def rehearsal(database: Database) -> Iterator[tuple[Session, Connection]]:
    """A session whose commits stay inside an outer transaction: nothing is
    saved unless the connection itself commits."""
    with database.engine.connect() as connection:
        # Explicit: the driver only begins a transaction before a write, and
        # without one releasing the session's savepoint would save it.
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            yield db, connection


class Changes:
    """The changes of one server: prepared here, saved by ``confirm``."""

    def __init__(self, database: Database, *, sync_enabled: bool) -> None:
        self._database, self._sync_enabled = database, sync_enabled
        self._prepared: OrderedDict[str, Prepared] = OrderedDict()
        self._lock = threading.Lock()

    def prepare(self, summary: str, build: Callable[[str], Apply]) -> McpChange:
        """Rehearse and show a change. ``build`` gets the change's id, the
        submission id of what it creates: confirmed twice, saved once."""
        change_id = str(uuid4())
        apply = build(change_id)
        with tool_errors(), rehearsal(self._database) as (db, _):
            outcome = apply(db)
        shown = without_assigned(outcome.after)
        with self._lock:
            self._prepared[change_id] = Prepared(summary, apply, shown)
            while len(self._prepared) > PENDING_LIMIT:
                self._prepared.popitem(last=False)
        return McpChange(
            change_id=change_id,
            summary=summary,
            before=outcome.before,
            # A new record has no id yet; an edited one keeps its own.
            after=outcome.after if outcome.before is not None else shown,
            position_after=without_assigned(outcome.position),
            warnings=list(outcome.warnings),
        )

    def confirm(self, change_ids: list[str]) -> list[McpConfirmation]:
        """Save the changes in order; the first failure stops the rest."""
        answers: list[McpConfirmation] = []
        with self._lock:
            stopped = False
            for change_id in change_ids:
                if stopped:
                    answers.append(
                        McpConfirmation(
                            change_id=change_id, status="not_attempted", message="Uma mudança anterior falhou."
                        )
                    )
                    continue
                try:
                    answers.append(self._save(change_id))
                except ToolError as exc:
                    stopped = True
                    answers.append(McpConfirmation(change_id=change_id, status="failed", message=str(exc)))
        return answers

    def _save(self, change_id: str) -> McpConfirmation:
        prepared = self._prepared.get(change_id)
        if prepared is None:
            raise ToolError("Mudança não encontrada: prepare de novo e mostre o resultado antes de confirmar.")
        if prepared.confirmation is not None:
            return prepared.confirmation
        with tool_errors(), rehearsal(self._database) as (db, connection):
            outcome = prepared.apply(db)
            if without_assigned(outcome.after) != prepared.shown:
                raise ToolError(
                    "A carteira mudou desde que esta mudança foi preparada e o resultado seria outro. Prepare de novo."
                )
            db.close()
            connection.commit()
        self._ask_for_prices(outcome.instruments)
        prepared.confirmation = McpConfirmation(
            change_id=change_id, status="saved", message=prepared.summary, record=outcome.after
        )
        return prepared.confirmation

    def _ask_for_prices(self, instruments: tuple[int, ...]) -> None:
        """Leave the sync to the app's process (``jobs.external_syncs``)."""
        if not self._sync_enabled:
            return
        with self._database.session() as db:
            for instrument_id in dict.fromkeys(instruments):
                instrument = db.get(Instrument, instrument_id)
                if instrument is not None and instrument.market != BANK_MARKET:
                    queue_sync(db, instrument_id)
