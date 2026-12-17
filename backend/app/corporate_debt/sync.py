"""Keeps a debenture, CRI or CRA up to date: the registry's terms, the payments
and the prices."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session, select

from ..database import Database
from ..models import (
    DailyPrice,
    Instrument,
    MarketDataSync,
    utc_now,
)
from ..sources.corporate_data import (
    CorporateData,
)
from .services import (
    SOURCE,
    _save,
    debenture_instrument,
    kind_of,
    securitized_instrument,
)

logger = logging.getLogger(__name__)


LOOKBACK = timedelta(days=10)


def _finish(db: Session, sync: MarketDataSync, first: date) -> None:
    """The sync ended well: the screen stops showing it as running."""
    sync.covered_from = min(first, sync.covered_from) if sync.covered_from else first
    sync.covered_through = date.today()
    sync.status, sync.last_error, sync.last_success_at = "ready", None, utc_now()
    sync.stage = sync.stage_detail = sync.progress_done = sync.progress_total = None
    sync.last_full_sync_at = utc_now()
    db.add(sync)
    db.commit()


def synchronize_corporate(
    database: Database, instrument_id: int, data: CorporateData | None, *, download: bool = True
) -> bool:
    """A debenture's marks (ANBIMA, else the SND's curve) and payments from a
    little before its first movement; a CRI or CRA's months from CVM."""
    from ..market.data import _instrument_lock, requested_start, sync_record

    lock = _instrument_lock(instrument_id)
    if not lock.acquire(blocking=False):
        return False
    try:
        with database.session() as db:
            instrument = db.get(Instrument, instrument_id)
            kind = kind_of(instrument)
            if kind is None:
                return False
            first = requested_start(db, instrument_id)
            sync = sync_record(db, instrument_id) or MarketDataSync(instrument_id=instrument_id)
            sync.status, sync.last_attempt_at, sync.last_error = "syncing", utc_now(), None
            db.add(sync)
            db.commit()
            db.refresh(sync)
            if first is None or data is None or not download:
                sync.status = "ready" if first is None or not download else "error"
                db.add(sync)
                db.commit()
                return first is None or not download
            try:
                if kind == "securitized":
                    data.ensure_securitized(refresh=False)
                    found = data.securitized(instrument.ticker)
                    if found is None:
                        raise LookupError(f"{instrument.ticker} não está nos informes mensais da CVM")
                    securitized_instrument(db, found[0], found[1], None)
                    _finish(db, sync, first)
                    return True
                today = date.today()
                code = instrument.ticker
                entry = data.debenture(code)
                if entry is not None:
                    debenture_instrument(db, entry)
                curve = {price.day: price for price in data.curve_prices(code, first - LOOKBACK, today)}
                indicative = {item.day: item for item in data.indicatives(code, first - LOOKBACK)}
                _save(instrument, events=[event.as_metadata() for event in data.events(code, today)])
                stored = {
                    row.trading_date: row
                    for row in db.exec(select(DailyPrice).where(DailyPrice.instrument_id == instrument_id)).all()
                }
                for day in sorted(set(curve) | set(indicative)):
                    point, mark = curve.get(day), indicative.get(day)
                    previous = json.loads(stored[day].raw_data or "{}") if day in stored else {}
                    curve_price = (
                        point.price if point else (Decimal(previous["curve"]) if previous.get("curve") else None)
                    )
                    if curve_price is None:
                        continue  # An indicative price on a day without the curve: kept for later, not a mark.
                    close = curve_price
                    extra = json.dumps(
                        {
                            "curve": str(point.price) if point else previous.get("curve"),
                            "indicative": str(mark.price) if mark else previous.get("indicative"),
                            "rate": str(mark.rate) if mark and mark.rate is not None else previous.get("rate"),
                            "par": str(mark.par) if mark and mark.par is not None else previous.get("par"),
                        },
                        sort_keys=True,
                    )
                    row = stored.get(day)
                    if row is not None and row.close == close and row.raw_data == extra:
                        continue
                    if row is None:
                        row = DailyPrice(
                            instrument_id=instrument_id, trading_date=day, close=close, currency="BRL", source=SOURCE
                        )
                    row.close, row.raw_data, row.source = close, extra, SOURCE
                    row.adjustment_basis, row.currency, row.updated_at = "unadjusted", "BRL", utc_now()
                    db.add(row)
                db.add(instrument)
                _finish(db, sync, first)
                return True
            except Exception:
                logger.exception("Falha ao atualizar o título de crédito privado %s", instrument_id)
                db.rollback()
                sync = db.get(MarketDataSync, sync.id)
                sync.status, sync.last_attempt_at = "error", utc_now()
                sync.last_error = (
                    "Não foi possível atualizar os valores e pagamentos deste título. Tente novamente."
                    if kind == "securitized"
                    else "Não foi possível atualizar os preços e eventos da debênture. Tente novamente."
                )
                db.add(sync)
                db.commit()
                return False
    finally:
        lock.release()
