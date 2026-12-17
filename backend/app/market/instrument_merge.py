"""One instrument per security across B3 ticker changes.

A note from 2020 says RBIV11; since 15/09/2021 the same fund trades as
RBHG11. When B3's catalog links the old code to the new one (see
``listed_securities.infer_successors``), the trades of the old code move to
the instrument of the current code, or the instrument takes the current code
when there is none yet. Everything else the old instrument had (quotes,
events, automatic receipts) is derived data: it is dropped, and the next sync
of the current code rebuilds it across every code of the chain.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from sqlalchemy import delete, or_, update
from sqlmodel import Session, select

from ..database import Database
from ..models import (
    CorporateAction,
    CorporateActionCredit,
    CorporateActionEvidence,
    CorporateActionRevision,
    CurrentQuote,
    DailyPrice,
    Instrument,
    ListedSecurity,
    MarketDataSync,
    Movement,
    NoteSecurityTicker,
    utc_now,
)

logger = logging.getLogger(__name__)
AUTOMATIC = {"automatic", "automatic_pending"}


def current_codes(db: Session) -> dict[str, str]:
    """Old code -> the code the security trades under now."""
    successor = {
        row.ticker: row.successor_ticker
        for row in db.exec(select(ListedSecurity).where(ListedSecurity.market == "B3")).all()
        if row.successor_ticker
    }
    found = {}
    for ticker in successor:
        current, seen = ticker, {ticker}
        while (following := successor.get(current)) and following not in seen:
            current = following
            seen.add(current)
        found[ticker] = current
    return found


def _confirmed_receipts(db: Session, instrument_id: int) -> bool:
    actions = select(CorporateAction.id).where(CorporateAction.instrument_id == instrument_id)
    credits = db.exec(
        select(CorporateActionCredit.reconciliation_status).where(
            CorporateActionCredit.corporate_action_id.in_(actions)
        )
    ).all()
    return any(status not in AUTOMATIC for status in credits)


def _drop_derived(db: Session, instrument_id: int) -> None:
    actions = select(CorporateAction.id).where(
        or_(CorporateAction.instrument_id == instrument_id, CorporateAction.target_instrument_id == instrument_id)
    )
    for table in (CorporateActionCredit, CorporateActionEvidence, CorporateActionRevision):
        db.exec(delete(table).where(table.corporate_action_id.in_(actions)))
    db.exec(
        delete(CorporateAction).where(
            or_(CorporateAction.instrument_id == instrument_id, CorporateAction.target_instrument_id == instrument_id)
        )
    )
    for table in (DailyPrice, CurrentQuote, MarketDataSync):
        db.exec(delete(table).where(table.instrument_id == instrument_id))


def merge_instrument(db: Session, instrument: Instrument, current: str) -> int | None:
    """Move the instrument onto its current code. The instrument that holds
    the trades afterwards, or None when left as it is."""
    from .data import queue_sync

    if _confirmed_receipts(db, instrument.id):
        # A receipt the investor confirmed is not thrown away silently.
        logger.warning(
            "%s virou %s, mas tem recebimentos confirmados: instrumentos mantidos separados", instrument.ticker, current
        )
        return None
    target = db.exec(
        select(Instrument).where(Instrument.market == instrument.market, Instrument.ticker == current)
    ).one_or_none()
    old = instrument.ticker
    _drop_derived(db, instrument.id)
    if target is None:
        instrument.ticker = current
        db.add(instrument)
        target = instrument
    else:
        db.exec(update(Movement).where(Movement.instrument_id == instrument.id).values(instrument_id=target.id))
        if target.instrument_type in (None, "UNKNOWN") and instrument.instrument_type not in (None, "UNKNOWN"):
            target.instrument_type, target.classification_source = (
                instrument.instrument_type,
                instrument.classification_source,
            )
            db.add(target)
        db.flush()
        db.delete(instrument)
    # Securities the investor named in notes point at the current code too.
    for named in db.exec(select(NoteSecurityTicker).where(NoteSecurityTicker.ticker == old)).all():
        named.ticker, named.updated_at = current, utc_now()
        db.add(named)
    db.flush()
    queue_sync(db, target.id)  # Quotes and events again, from the first trade of every code.
    logger.info("%s juntado a %s", old, current)
    return target.id


def merge_renamed_instruments(database: Database, only: Iterable[int] | None = None) -> dict[int, int]:
    """Merge every instrument (or those in `only`) whose code B3 says changed.
    Old instrument id -> the instrument that holds its trades now."""
    from .data import _instrument_lock

    wanted = None if only is None else set(only)
    with database.session() as db:
        codes = current_codes(db)
        if not codes:
            return {}
        plans = [
            (instrument.id, codes[instrument.ticker])
            for instrument in db.exec(
                select(Instrument).where(Instrument.market == "B3", Instrument.ticker.in_(list(codes)))
            ).all()
            if wanted is None or instrument.id in wanted
        ]
    moved: dict[int, int] = {}
    for instrument_id, current in plans:
        lock = _instrument_lock(instrument_id)
        if not lock.acquire(blocking=False):
            continue  # Syncing now: merged on the next pass.
        try:
            with database.session() as db:
                instrument = db.get(Instrument, instrument_id)
                if instrument is None:
                    continue
                target_id = merge_instrument(db, instrument, current)
                db.commit()
                if target_id is not None:
                    moved[instrument_id] = target_id
        finally:
            lock.release()
    return moved
