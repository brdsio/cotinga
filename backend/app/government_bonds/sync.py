"""Keeps a Tesouro Direto bond up to date: the catalog's entry, the payments
and the prices."""

from __future__ import annotations

import json
import logging
from datetime import date
from decimal import Decimal

from sqlmodel import select

from ..background import lane_acquire, lane_release
from ..database import Database
from ..models import (
    DailyPrice,
    Instrument,
    MarketDataSync,
    utc_now,
)
from ..sources.tesouro_direto import TesouroData
from .services import (
    LOOKBACK,
    SOURCE,
    _apply_entry,
    entry_of,
    is_bond,
)

logger = logging.getLogger(__name__)


def synchronize_bond(
    database: Database, instrument_id: int, data: TesouroData | None, *, download: bool = True
) -> bool:
    """The bond's prices and payments, from a little before its first movement to today."""
    from ..market.data import _instrument_lock, _stage, requested_start, sync_record

    lock = _instrument_lock(instrument_id)
    if not lock.acquire(blocking=False):
        return False
    lane = None
    try:
        with database.session() as db:
            instrument = db.get(Instrument, instrument_id)
            if not is_bond(instrument):
                return False
            sync = sync_record(db, instrument_id) or MarketDataSync(instrument_id=instrument_id)
            sync.status, sync.last_attempt_at, sync.last_error = "syncing", utc_now(), None
            db.add(sync)
            db.commit()
            db.refresh(sync)
            first = requested_start(db, instrument_id)
            if first is None or data is None:
                sync.status = "ready" if first is None else "error"
                sync.last_error = None if first is None else "Preços do Tesouro Direto indisponíveis."
                db.add(sync)
                db.commit()
                return first is None
            try:
                _stage(db, sync, "bond_prices")
                if download and not data.ensure(refresh=False):
                    raise RuntimeError("Tesouro Transparente indisponível.")
                entry = data.entry(entry_of(instrument).code) or entry_of(instrument)
                lane = lane_acquire(f"preços de {entry.name}")
                _apply_entry(instrument, entry, data.payments(entry) if data.entry(entry.code) else None)
                db.add(instrument)
                stored = {
                    row.trading_date: row
                    for row in db.exec(
                        select(DailyPrice).where(
                            DailyPrice.instrument_id == instrument_id, DailyPrice.trading_date >= first - LOOKBACK
                        )
                    ).all()
                }
                for price in data.prices(entry, first - LOOKBACK):
                    if price.sell_price is None:
                        continue
                    extra = json.dumps(
                        {
                            "buy_price": _text(price.buy_price),
                            "buy_rate": _text(price.buy_rate),
                            "sell_rate": _text(price.sell_rate),
                        },
                        sort_keys=True,
                    )
                    row = stored.get(price.day)
                    if row is not None and row.close == price.sell_price and row.raw_data == extra:
                        continue
                    if row is None:
                        row = DailyPrice(
                            instrument_id=instrument_id,
                            trading_date=price.day,
                            close=price.sell_price,
                            currency="BRL",
                            source=SOURCE,
                        )
                    row.close, row.raw_data, row.source = price.sell_price, extra, SOURCE
                    row.adjustment_basis, row.currency, row.updated_at = "unadjusted", "BRL", utc_now()
                    db.add(row)
                today = date.today()
                sync.covered_from = min(first, sync.covered_from) if sync.covered_from else first
                sync.covered_through = today
                sync.status, sync.last_error, sync.last_success_at = "ready", None, utc_now()
                sync.stage = sync.stage_detail = sync.progress_done = sync.progress_total = None
                sync.last_full_sync_at = utc_now()
                db.add(sync)
                db.commit()
                return True
            except Exception:
                logger.exception("Falha ao atualizar os preços do título %s", instrument_id)
                db.rollback()
                sync = db.get(MarketDataSync, sync.id)
                sync.status, sync.last_error, sync.last_attempt_at = (
                    "error",
                    "Não foi possível atualizar os preços do título. Tente novamente.",
                    utc_now(),
                )
                sync.stage = sync.stage_detail = sync.progress_done = sync.progress_total = None
                db.add(sync)
                db.commit()
                return False
    finally:
        lane_release(lane)
        lock.release()


def _text(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")
