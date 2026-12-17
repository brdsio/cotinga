"""Listed securities (B3): trades, their instruments and distributions."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response
from sqlmodel import Session, select

from ..core.errors import ResourceNotFoundError
from ..dependencies import AppRuntime, Authenticated, CsrfProtected, DatabaseSession, TrustedOrigin
from ..investments.evolution import instrument_returns
from ..listed.services import (
    TradeConflictError,
    confirm_distribution,
    correct_trade,
    create_trade,
    investment_for_user,
    stored_instrument_quote,
)
from ..market.data import yahoo_close
from ..market.instrument_classification import classification_response, identify_instrument
from ..market.listed_securities import ensure_catalog, ticker_chain, years_since
from ..models import Instrument, Movement
from ..schemas import (
    ConfirmDistributionRequest,
    CreateTradeRequest,
    DeleteTradeRequest,
    InstrumentQuoteResponse,
    InstrumentSessionResponse,
    ListedDetailsResponse,
    MessageResponse,
    TickerRequest,
    TradeResponse,
    UpdateTradeRequest,
)
from ..sources.b3_history import B3HistoryUnavailable
from ..sources.yahoo import YahooSymbolNotFound
from .common import unprocessable

router = APIRouter(tags=["listed"])

TICKER = Query(min_length=4, max_length=12, pattern=r"^[A-Za-z0-9]+$")


def _mark_checked(db: Session, result: TradeResponse, checked: str) -> TradeResponse:
    """Record the check of a saved trade ("pending": the sync checks it)."""
    trade = db.get(Movement, result.id)
    trade.market_check, trade.market_check_note = ("ok", None) if checked == "ok" else (None, None)
    db.add(trade)
    db.commit()
    return result.model_copy(update={"market_check": trade.market_check, "market_check_note": None})


@router.post("/api/listed/movements", response_model=TradeResponse, status_code=201)
def add_trade(
    payload: CreateTradeRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
    response: Response,
):
    assert auth.user.id is not None
    try:
        checked = runtime.check_listing(db, payload.ticker, payload.trade_date)
        if runtime.sync_enabled:
            identify_instrument(db, payload.ticker, unverified_ok=checked == "pending")
        result, created = create_trade(db, auth.user.id, payload)
        if created and runtime.b3_history is not None:
            result = _mark_checked(db, result, checked)
    except (ResourceNotFoundError, YahooSymbolNotFound) as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise unprocessable(exc) from exc
    except TradeConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not created:
        response.status_code = 200
    if created and runtime.sync_enabled:
        runtime.schedule_sync(background, db, result.instrument_id)
    return result


@router.patch("/api/listed/movements/{trade_id}", response_model=TradeResponse)
def update_trade(
    trade_id: int,
    payload: UpdateTradeRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
):
    assert auth.user.id is not None
    try:
        if runtime.sync_enabled:
            trade = db.exec(
                select(Movement).where(
                    Movement.id == trade_id, Movement.user_id == auth.user.id, Movement.deleted_at.is_(None)
                )
            ).one_or_none()
            if trade is None:
                raise ResourceNotFoundError("Operação não encontrada.")
            checked = runtime.check_listing(db, payload.ticker, payload.trade_date)
            identify_instrument(db, payload.ticker, unverified_ok=checked == "pending")
        result = correct_trade(db, auth.user.id, trade_id, payload.version, payload)
        if runtime.b3_history is not None:
            result = _mark_checked(db, result, checked)
    except YahooSymbolNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except TradeConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise unprocessable(exc) from exc
    if runtime.sync_enabled:
        runtime.schedule_sync(background, db, result.instrument_id)
    return result


@router.delete("/api/listed/movements/{trade_id}", response_model=MessageResponse)
def remove_trade(
    trade_id: int, payload: DeleteTradeRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin
):
    assert auth.user.id is not None
    try:
        correct_trade(db, auth.user.id, trade_id, payload.version)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except TradeConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise unprocessable(exc) from exc
    return MessageResponse(message="Operação excluída. A posição foi recalculada.")


@router.get("/api/listed/{instrument_id}", response_model=ListedDetailsResponse)
def investment_details(
    instrument_id: int,
    db: DatabaseSession,
    auth: Authenticated,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
):
    assert auth.user.id is not None
    try:
        return investment_for_user(
            db, auth.user.id, instrument_id, portfolio_id, investment_account_id, returns=instrument_returns
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/instruments/quote", response_model=InstrumentQuoteResponse)
def instrument_quote(db: DatabaseSession, auth: Authenticated, ticker: str = TICKER):
    try:
        return stored_instrument_quote(db, ticker)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/instruments/session", response_model=InstrumentSessionResponse)
def instrument_session(
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: Authenticated,
    ticker: str = TICKER,
    day: date = Query(alias="date"),
):
    """The close of a past session, to suggest the price of a past trade."""
    history = runtime.b3_history
    code = ticker.upper()
    if history is None:
        raise HTTPException(404, "Cotações históricas da B3 indisponíveis.")
    if not history.cached(day.year):
        # Never wait for B3's year: Yahoo's close of the day, in that day's
        # units, while the year is fetched in the background.
        runtime.prefetch(day.year)
        close = yahoo_close(code, day)
        if close is None:
            raise HTTPException(404, f"Sem cotação de {code} em {day:%d/%m/%Y}.")
        suggestion = format(close.normalize(), "f")
        return InstrumentSessionResponse(
            ticker=code,
            traded_ticker=code,
            trading_date=day,
            close=close,
            suggested_unit_price=suggestion,
            source="yahoo",
        )
    try:
        if not ensure_catalog(db, history, years_since(history, day.year), refresh=False):
            runtime.prefetch(day.year)  # Later codes of the same security may be missing.
        codes = {row.ticker for row in ticker_chain(db, code)} | {code}
        sessions = list(history.sessions(codes, day, day))
    except B3HistoryUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if not sessions:
        raise HTTPException(404, f"{code} não teve negócios na B3 em {day:%d/%m/%Y}.")
    session = next((item for item in sessions if item.ticker == code), sessions[0])
    suggestion = format(session.close.normalize(), "f")
    return InstrumentSessionResponse(
        ticker=code,
        traded_ticker=session.ticker,
        trading_date=session.trading_date,
        open=session.open,
        high=session.high,
        low=session.low,
        close=session.close,
        suggested_unit_price=suggestion,
    )


@router.post("/api/instruments/metadata")
def instrument_metadata(
    payload: TickerRequest, db: DatabaseSession, runtime: AppRuntime, auth: CsrfProtected, _: TrustedOrigin
):
    ticker = payload.ticker.upper()
    checked = "ok"
    if payload.trade_date is not None:
        # Codes no longer traded are known from the official quotes of
        # their years; a year not fetched yet is fetched in the background.
        try:
            checked = runtime.check_listing(db, ticker, payload.trade_date)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
    try:
        if runtime.sync_enabled:
            instrument = identify_instrument(db, ticker, unverified_ok=checked == "pending")
            db.commit()
        else:
            instrument = db.exec(
                select(Instrument).where(Instrument.market == "B3", Instrument.ticker == ticker)
            ).one_or_none() or Instrument(market="B3", ticker=ticker)
        return classification_response(instrument)
    except YahooSymbolNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise unprocessable(exc) from exc


@router.post("/api/corporate-actions/{action_id}/receipts", response_model=MessageResponse)
def distribution_receipt(
    action_id: int, payload: ConfirmDistributionRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin
):
    try:
        confirm_distribution(db, auth.user.id, action_id, payload)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except TradeConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise unprocessable(exc) from exc
    return MessageResponse(
        message="Cálculo automático restaurado."
        if payload.restore_automatic
        else "Recebimento salvo conforme os valores informados."
    )
