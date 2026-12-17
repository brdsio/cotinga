"""The market data machinery as the screens see it: status, calendar, the update queue."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import (
    BaseModel,
    Field,
)

from .common import AssetClass, SyncStage, SyncStatus


class PrefetchRequest(BaseModel):
    trade_date: date


class MarketCalendarResponse(BaseModel):
    year: int
    # "b3": B3's own sessions (the year is cached); "rules": national holidays.
    source: str
    closed: list[date]


class FailedTradeCheck(BaseModel):
    """A trade B3's official quotes refused: the code did not trade that day at that price."""

    id: int
    trade_date: date
    message: str | None = None


class MarketDataStatusResponse(BaseModel):
    instrument_id: int
    ticker: str
    # What the status line names while it updates ("Atualizando fundos").
    asset_class: AssetClass = "equity"
    status: SyncStatus
    stage: SyncStage | None = None
    stage_detail: str | None = None
    progress_done: int | None = None
    progress_total: int | None = None
    documents_pending: int = 0
    documents_checking: bool = False
    last_success_at: datetime | None = None
    last_error: str | None = None
    trades_checking: int = 0
    trades_failed: list[FailedTradeCheck] = []


class RefreshQuotesRequest(BaseModel):
    """The listed investments on the screen, to be refreshed ahead of the rest."""

    instrument_ids: list[int] = Field(default_factory=list, max_length=500)


class RefreshRunningResponse(BaseModel):
    instrument_id: int
    ticker: str
    kind: Literal["quote", "sync"]
    group: Literal["open", "closed"]


class RefreshQueuedResponse(BaseModel):
    instrument_id: int
    ticker: str


class RefreshGroupResponse(BaseModel):
    """The full syncs of the round (the quote of the minute is not announced)."""

    total: int = 0
    done: int = 0
    failed: int = 0
    waiting: int = 0
    # A quote of the minute runs or waits: the positions are reloaded when it lands.
    quotes_pending: bool = False
    # Who waits for a full sync, in the order they will run.
    queued: list[RefreshQueuedResponse] = []
    # When the group's last round ended: what is held ends before what was sold.
    completed_at: datetime | None = None


class RefreshFailureResponse(BaseModel):
    instrument_id: int
    ticker: str
    message: str


class RefreshStepResponse(BaseModel):
    """One of the round's downloads: the day's public files."""

    name: str
    state: Literal["waiting", "running", "done", "failed"]


class RefreshQueueResponse(BaseModel):
    """The update queue as the investor sees it: what runs, how far each
    group is (what is held first, then what was sold), what failed."""

    busy: bool = False
    running: RefreshRunningResponse | None = None
    groups: dict[Literal["open", "closed"], RefreshGroupResponse]
    failures: list[RefreshFailureResponse] = []
    started_at: datetime | None = None
    last_completed_at: datetime | None = None
    steps: list[RefreshStepResponse] = []


class MarketDataActivityResponse(BaseModel):
    queue: RefreshQueueResponse
    instruments: list[MarketDataStatusResponse]
