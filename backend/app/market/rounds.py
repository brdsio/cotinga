"""The daily rounds that ended, kept in the database: a restart on the
same day does not run the round again."""

from __future__ import annotations

from datetime import date, datetime

from sqlmodel import select

from ..database import Database
from ..models import MarketRound, utc_now


def last_round(database: Database) -> MarketRound | None:
    """The latest round that ended; None before the first."""
    with database.session() as db:
        return db.exec(select(MarketRound).order_by(MarketRound.query_date.desc()).limit(1)).first()


def record_round(database: Database, query_date: date, completed_at: datetime | None = None) -> None:
    with database.session() as db:
        row = db.exec(select(MarketRound).where(MarketRound.query_date == query_date)).one_or_none()
        row = row or MarketRound(query_date=query_date)
        row.completed_at = completed_at or utc_now()
        db.add(row)
        db.commit()
