"""The market data machinery as the screens see it: the update queue, each
instrument's sync, B3's calendar and the stored public documents."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response
from sqlmodel import select

from ..bank_securities import services as bank_services
from ..core.errors import ResourceNotFoundError
from ..corporate_debt import services as corporate_services
from ..dependencies import AppRuntime, Authenticated, CsrfProtected, DatabaseSession, TrustedOrigin
from ..funds import services as fund_services
from ..government_bonds import services as bond_services
from ..listed.services import investment_for_user
from ..market.calendar import closed_weekdays, national_closed_weekdays
from ..market.data import quote_due
from ..models import CurrentQuote, Instrument, Movement, SourceDocument
from ..schemas import (
    MarketCalendarResponse,
    MarketDataActivityResponse,
    MarketDataStatusResponse,
    MessageResponse,
    PrefetchRequest,
    RefreshQuotesRequest,
)

router = APIRouter(tags=["market-data"])


@router.post("/api/market-data/prefetch", status_code=202)
def prefetch_market_data(payload: PrefetchRequest, runtime: AppRuntime, auth: CsrfProtected, _: TrustedOrigin):
    """The trade form picked a past date: fetch that year meanwhile."""
    runtime.prefetch(payload.trade_date.year)
    return MessageResponse(message="Preparando as cotações oficiais.")


@router.get("/api/market-calendar", response_model=MarketCalendarResponse)
def market_calendar(
    runtime: AppRuntime,
    auth: Authenticated,
    year: int = Query(ge=1990, le=2100),
    market: Literal["B3", "ANBIMA"] = "B3",
):
    """B3's sessions, or the national banking days of fixed income at banks and CETIP."""
    source, closed = closed_weekdays(year, runtime.b3_history) if market == "B3" else national_closed_weekdays(year)
    return MarketCalendarResponse(year=year, source=source, closed=closed)


@router.get("/api/market-data/status", response_model=list[MarketDataStatusResponse])
def market_data_status(db: DatabaseSession, runtime: AppRuntime, auth: Authenticated):
    """What the sync is doing for each instrument the investor holds."""
    assert auth.user.id is not None
    return runtime.data_status(db, auth.user.id)


@router.get("/api/market-data/activity", response_model=MarketDataActivityResponse)
def market_data_activity(db: DatabaseSession, runtime: AppRuntime, auth: Authenticated):
    """The update queue and every sync of the investor's instruments."""
    assert auth.user.id is not None
    return runtime.activity(db, auth.user.id)


@router.post("/api/market-data/refresh", response_model=MarketDataActivityResponse, status_code=202)
def refresh_quotes(
    payload: RefreshQuotesRequest, db: DatabaseSession, runtime: AppRuntime, auth: CsrfProtected, _: TrustedOrigin
):
    """The quotes of the listed investments on the screen, ahead of
    everything else in the queue, when they may have moved: once a minute
    while B3 is open, once after the close. Investimentos asks on opening
    and every minute after."""
    assert auth.user.id is not None
    if payload.instrument_ids and runtime.refresh_queue.started:
        owned = db.exec(
            select(Movement.instrument_id)
            .where(
                Movement.user_id == auth.user.id,
                Movement.deleted_at.is_(None),
                Movement.instrument_id.in_(payload.instrument_ids),
            )
            .distinct()
        ).all()
        listed = db.exec(select(Instrument.id).where(Instrument.id.in_(owned), Instrument.market == "B3")).all()
        quotes = {
            quote.instrument_id: quote
            for quote in db.exec(select(CurrentQuote).where(CurrentQuote.instrument_id.in_(listed))).all()
        }
        runtime.refresh_queue.enqueue(
            (instrument_id, "quote", "open")
            for instrument_id in listed
            if quote_due(quotes.get(instrument_id), is_session=runtime.is_session)
        )
    return runtime.activity(db, auth.user.id)


@router.post("/api/instruments/{instrument_id}/sync", response_model=MessageResponse, status_code=202)
def retry_sync(
    instrument_id: int,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
    start: date | None = None,
    end: date | None = None,
):
    assert auth.user.id is not None
    if runtime.own_source(db, instrument_id):
        if not (
            fund_services.owns_fund(db, auth.user.id, instrument_id)
            or bond_services.owns_bond(db, auth.user.id, instrument_id)
            or bank_services.owns_bank(db, auth.user.id, instrument_id)
            or corporate_services.owns_corporate(db, auth.user.id, instrument_id)
        ):
            raise HTTPException(404, "Investimento não encontrado neste contexto.")
    else:
        try:
            # Only whether the investor owns it: no return to work out.
            investment_for_user(db, auth.user.id, instrument_id, returns=lambda *_: (None, None))
        except ResourceNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
    if start and end and start > end:
        raise HTTPException(422, "O início do intervalo deve ser anterior ao fim.")
    if any(day and day > date.today() for day in (start, end)):
        raise HTTPException(422, "O intervalo não pode passar de hoje.")
    runtime.schedule_sync(background, db, instrument_id, start, end)
    return MessageResponse(message="Atualização iniciada.")


@router.get("/api/source-documents/{document_id}")
def source_document(document_id: int, db: DatabaseSession, auth: Authenticated):
    """The stored copy of a public document behind an event."""
    document = db.get(SourceDocument, document_id)
    if document is None or document.content is None:
        raise HTTPException(404, "Documento não encontrado.")
    extension = {"application/pdf": "pdf", "text/html": "html", "application/xml": "xml"}.get(
        document.content_type.split(";")[0], "bin"
    )
    name = "".join(char if char.isalnum() or char in "-_" else "_" for char in document.document_key)
    headers = {"Content-Disposition": f'inline; filename="{name}.{extension}"'}
    if extension != "pdf":
        # Third-party markup is shown, never run, and gets no access to the app.
        headers["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    return Response(document.content, media_type=document.content_type, headers=headers)
