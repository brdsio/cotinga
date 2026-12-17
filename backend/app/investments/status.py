"""What the status line of Investimentos lists for each instrument the
investor holds: the name it goes by and where its sync stands."""

from __future__ import annotations

from sqlmodel import Session, select

from ..funds.services import entry_of as fund_entry
from ..government_bonds.services import entry_of as bond_entry
from ..market.data import sync_record
from ..models import BANK_MARKET, Instrument, Movement


def shown_name(instrument: Instrument | None) -> str:
    """The name Investimentos lists: the fund's or the bond's, not its key."""
    if instrument is None:
        return ""
    if instrument.asset_class == "fund":
        return fund_entry(instrument).short_name
    if instrument.asset_class == "government_bond":
        return bond_entry(instrument).name
    return instrument.ticker


def data_status(
    db: Session, user_id: int, documents_pending: dict[int, int], documents_checking: set[int] = frozenset()
) -> list[dict]:
    """Per instrument the investor holds: the sync step and the trades still
    being checked against B3 (or that failed the check)."""
    trades = db.exec(select(Movement).where(Movement.user_id == user_id, Movement.deleted_at.is_(None))).all()
    by_instrument: dict[int, list[Movement]] = {}
    for trade in trades:
        by_instrument.setdefault(trade.instrument_id, []).append(trade)
    result = []
    for instrument_id, items in sorted(by_instrument.items()):
        instrument = db.get(Instrument, instrument_id)
        sync = sync_record(db, instrument_id)
        # Bank titles are marked to the curve: nothing to fetch, never queued,
        # so no sync record. Without one they would read as waiting forever.
        idle = "ready" if instrument and instrument.market == BANK_MARKET else "pending"
        result.append(
            {
                "instrument_id": instrument_id,
                "ticker": shown_name(instrument),
                "asset_class": instrument.asset_class if instrument else "equity",
                "status": sync.status if sync else idle,
                "stage": sync.stage if sync else None,
                "stage_detail": sync.stage_detail if sync else None,
                "progress_done": sync.progress_done if sync else None,
                "progress_total": sync.progress_total if sync else None,
                "documents_pending": documents_pending.get(instrument_id, 0),
                "documents_checking": instrument_id in documents_checking,
                "last_success_at": sync.last_success_at if sync else None,
                "last_error": sync.last_error if sync else None,
                "trades_checking": sum(
                    1 for trade in items if trade.market_check is None and instrument and instrument.market == "B3"
                ),
                "trades_failed": [
                    {"id": trade.id, "trade_date": trade.movement_date.isoformat(), "message": trade.market_check_note}
                    for trade in items
                    if trade.market_check == "failed"
                ],
            }
        )
    return result
