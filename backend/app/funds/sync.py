"""Keeps a fund's quotas up to date from CVM's daily report; a FIP's, from
its reports every four months, repeated on the CDI's days."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import select

from ..background import lane_acquire, lane_release
from ..database import Database
from ..market.benchmarks import CDI
from ..market.benchmarks import days as benchmark_days
from ..market.calendar import B3
from ..models import (
    DailyPrice,
    Instrument,
    MarketDataSync,
    Movement,
    utc_now,
)
from ..sources.cvm_fip import carried
from ..sources.cvm_funds import (
    FIP_TYPE,
    FundData,
)
from .services import (
    FIP_MOVEMENT_SOURCE,
    FIP_SOURCE,
    SOURCE,
    _apply_entry,
    entry_of,
    is_fund,
)

logger = logging.getLogger(__name__)


# Quotas before the first movement: the application day's quota is known
# even when the quota of that day came out later.
LOOKBACK = timedelta(days=10)
# A FIP's quota is its last report's, filed every four months (some late):
# the one before the first movement is looked for up to a year back.
FIP_LOOKBACK = timedelta(days=400)


def movement_quotas(db, instrument_id: int, before: date | None) -> list[tuple[date, Decimal]]:
    """The quotas the movements were registered at before a FIP's first
    report (``before``; every one while it has none): a FIP may call
    capital before reporting a quota. The last movement of a day sets it."""
    query = select(Movement).where(Movement.instrument_id == instrument_id, Movement.deleted_at.is_(None))
    if before is not None:
        query = query.where(Movement.movement_date < before)
    quotas = {m.movement_date: m.unit_price for m in db.exec(query.order_by(Movement.movement_date, Movement.id))}
    return sorted(quotas.items())


def aligned_days(db, start: date, end: date) -> list[date]:
    """The days a FIP's quota is repeated on: the CDI's, then B3's sessions
    after the last one (the CDI of a day comes out on the next)."""
    days = benchmark_days(db, CDI, start, end)
    day = days[-1] + timedelta(days=1) if days else start
    while day <= end:
        if B3.is_session(day):
            days.append(day)
        day += timedelta(days=1)
    return days


def _apply_terms(instrument: Instrument, data: FundData, download: bool) -> None:
    """CVM's redemption terms of the fund, from its latest annual statement."""
    if download:
        data.ensure_redemption_terms(refresh=False)
    terms = data.redemption_terms(entry_of(instrument).cnpj)
    metadata = json.loads(instrument.metadata_json or "{}")
    metadata["redemption_terms"] = terms.as_metadata() if terms else None
    instrument.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)


def _period_label(period: str) -> str:
    return period if len(period) == 4 else f"{period[4:]}/{period[:4]}"


def synchronize_fund(database: Database, instrument_id: int, data: FundData | None, *, download: bool = True) -> bool:
    """The fund's CVM quotas, from a little before its first movement to today."""
    from ..market.data import _instrument_lock, _stage, requested_start, sync_record

    lock = _instrument_lock(instrument_id)
    if not lock.acquire(blocking=False):
        return False
    lane = None
    try:
        with database.session() as db:
            instrument = db.get(Instrument, instrument_id)
            if not is_fund(instrument):
                return False
            sync = sync_record(db, instrument_id) or MarketDataSync(instrument_id=instrument_id)
            sync.status, sync.last_attempt_at, sync.last_error = "syncing", utc_now(), None
            db.add(sync)
            db.commit()
            db.refresh(sync)
            first = requested_start(db, instrument_id)
            today = date.today()
            if first is None or data is None:
                sync.status = "ready" if first is None else "error"
                sync.last_error = None if first is None else "Cotas de fundos indisponíveis."
                db.add(sync)
                db.commit()
                return first is None
            try:
                entry = entry_of(instrument)
                if download:
                    data.ensure_registry(refresh=False)
                fresh = data.entry(entry.cnpj, entry.subclass)
                if fresh is not None:
                    _apply_entry(instrument, fresh)
                fip = (fresh or entry).fund_type == FIP_TYPE
                _apply_terms(instrument, data, download)
                db.add(instrument)
                _stage(db, sync, "fund_quotes")

                def progress(period: str, done: int, total: int) -> None:
                    _stage(db, sync, "fund_quotes", _period_label(period), done, total)

                opened = None  # A FIP's first report.
                if fip:
                    reports = (
                        data.fip.quotes(entry.cnpj, entry.subclass, first - FIP_LOOKBACK, today, download=download)
                        if data.fip is not None
                        else []
                    )
                    # Before the first report, the quotas of the movements.
                    opened = reports[0][0] if reports else None
                    points = movement_quotas(db, instrument_id, opened) + reports
                    # The last quota (report or movement) on each day of the CDI.
                    series = carried(points, aligned_days(db, first - LOOKBACK, today))
                else:
                    series = data.quotes(
                        entry.cnpj,
                        entry.subclass,
                        first - LOOKBACK,
                        today,
                        download=download,
                        # The months CVM still corrects come from the cache: the
                        # round revises them after the new prices are in.
                        revise=False,
                        on_period=progress,
                    )
                source = FIP_SOURCE if fip else SOURCE

                def source_of(day: date) -> str:
                    if fip and (opened is None or day < opened):
                        return FIP_MOVEMENT_SOURCE
                    return source

                lane = lane_acquire(f"cotas de {entry.short_name}")  # The downloads are done: CPU from here.
                stored = {
                    row.trading_date: row
                    for row in db.exec(
                        select(DailyPrice).where(
                            DailyPrice.instrument_id == instrument_id, DailyPrice.trading_date >= first - LOOKBACK
                        )
                    ).all()
                }
                for day, quota in series:
                    row = stored.get(day)
                    kind = source_of(day)
                    if row is not None and row.close == quota and row.source == kind:
                        continue
                    if row is None:
                        row = DailyPrice(
                            instrument_id=instrument_id, trading_date=day, close=quota, currency="BRL", source=kind
                        )
                    row.close, row.source, row.adjustment_basis, row.currency, row.updated_at = (
                        quota,
                        kind,
                        "unadjusted",
                        "BRL",
                        utc_now(),
                    )
                    db.add(row)
                if fip:
                    # The repeated quotas are this sync's: a day off the CDI, a
                    # report CVM took back, or a movement's quota once the
                    # report came (or the movement went), goes.
                    wanted = {day for day, _ in series}
                    for day, row in stored.items():
                        if day not in wanted and row.source in (FIP_SOURCE, FIP_MOVEMENT_SOURCE):
                            db.delete(row)
                sync.covered_from = min(first, sync.covered_from) if sync.covered_from else first
                sync.covered_through = today
                sync.status, sync.last_error, sync.last_success_at = "ready", None, utc_now()
                sync.stage = sync.stage_detail = sync.progress_done = sync.progress_total = None
                sync.last_full_sync_at = utc_now()
                db.add(sync)
                db.commit()
                return True
            except Exception:
                logger.exception("Falha ao atualizar as cotas do fundo %s", instrument_id)
                db.rollback()
                sync = db.get(MarketDataSync, sync.id)
                sync.status, sync.last_error, sync.last_attempt_at = (
                    "error",
                    "Não foi possível atualizar as cotas do fundo. Tente novamente.",
                    utc_now(),
                )
                sync.stage = sync.stage_detail = sync.progress_done = sync.progress_total = None
                db.add(sync)
                db.commit()
                return False
    finally:
        lane_release(lane)
        lock.release()
