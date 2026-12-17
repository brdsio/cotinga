"""What Yahoo's client (``yahoo.py``) delivers, and what test doubles of it
return. B3's official sources do not go through it: COTAHIST closes
(``market_data.store_b3_prices``) and official documents
(``official_distributions``) are written to the database directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class MarketPrice:
    trading_date: date
    close: Decimal
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    adjustment_basis: str = "split_adjusted"
    basis_date: date | None = None


@dataclass(frozen=True, slots=True)
class MarketEvent:
    source_event_id: str
    event_type: str
    event_date: date
    amount_per_share: Decimal | None
    currency: str | None
    ratio_numerator: Decimal | None
    ratio_denominator: Decimal | None
    raw: dict[str, Any]


@dataclass(frozen=True, slots=True)
class MarketSeries:
    currency: str
    exchange_timezone: str
    prices: tuple[MarketPrice, ...]
    events: tuple[MarketEvent, ...]
    market_price: Decimal | None = None
    market_time: datetime | None = None
    missing_dates: tuple[date, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


class MarketSource(Protocol):
    def fetch(self, market: str, ticker: str, start: date, end: date) -> MarketSeries: ...
