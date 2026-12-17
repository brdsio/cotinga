"""Bank-issued fixed income (CDB, RDB, LC, LCI, LCA, LCD) and its issuers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, BackgroundTasks, Query, Response

from ..bank_securities import details, services
from ..dependencies import AppRuntime, Authenticated, CsrfProtected, DatabaseSession, TrustedOrigin
from ..schemas import (
    BankAvailableResponse,
    BankIssuerHistoryResponse,
    BankIssuerSearchResponse,
    BankMovementResponse,
    BankSecurityDetailsResponse,
    BankTitlesResponse,
    CreateBankMovementRequest,
    DeleteTradeRequest,
    MessageResponse,
    UpdateBankMovementRequest,
)
from .common import DomainErrors

router = APIRouter(tags=["bank"])
errors = DomainErrors(services.BankNotFound, services.BankConflict)


@router.get("/api/bank-securities/issuers/search", response_model=BankIssuerSearchResponse)
def search_bank_issuers(
    background: BackgroundTasks, runtime: AppRuntime, auth: Authenticated, q: str = Query("", max_length=120)
):
    """Institutions that issue CDB, RDB and the letters, by name or CNPJ,
    from the last quarter of Banco Central's IF.data registry."""
    issuers = runtime.bank_issuers
    ready = issuers.latest() is not None
    if not ready and runtime.sync_enabled:
        background.add_task(issuers.refresh)
    items = issuers.search(q.strip()) if ready and q.strip() else []
    return BankIssuerSearchResponse(ready=ready, items=[services.issuer_item(item) for item in items])


@router.get("/api/bank-securities/issuers/{cnpj}", response_model=BankIssuerHistoryResponse)
def bank_issuer(cnpj: str, runtime: AppRuntime, auth: Authenticated):
    """An institution in every quarter cached (its conglomerate over time)
    and the members of its conglomerate in the last one."""
    issuers = runtime.bank_issuers
    history = issuers.history(cnpj)
    current = history[-1] if history else None
    members = issuers.members(current.group, current.period) if current else []
    return BankIssuerHistoryResponse(
        issuer=services.issuer_item(current) if current else None,
        history=[services.issuer_item(item) for item in history],
        members=[services.issuer_item(item) for item in members],
    )


@router.get("/api/bank-securities", response_model=BankTitlesResponse)
def bank_titles(db: DatabaseSession, auth: Authenticated, held: bool = True):
    """The investor's titles: held today (a redemption, a new application
    to the same title), or every one ever held."""
    assert auth.user.id is not None
    return BankTitlesResponse(items=services.held_titles(db, auth.user.id, held))


@router.get("/api/bank-securities/available", response_model=BankAvailableResponse)
def bank_available(
    db: DatabaseSession,
    auth: Authenticated,
    instrument_id: int,
    portfolio_id: int,
    investment_account_id: int,
    day: date = Query(alias="date"),
    amount: Decimal | None = Query(default=None, gt=0, max_digits=24, decimal_places=2),
    whole: bool = False,
    movement_id: int | None = None,
    quantity: Decimal | None = Query(default=None, gt=0, max_digits=24, decimal_places=8),
    unit_price: Decimal | None = Query(default=None, gt=0, max_digits=24, decimal_places=8),
):
    """A title's value on the curve that day in a portfolio and platform,
    and the IR and IOF a redemption would withhold, to fill the form."""
    assert auth.user.id is not None
    with errors.translated():
        return services.bank_available(
            db,
            auth.user.id,
            instrument_id,
            portfolio_id,
            investment_account_id,
            day,
            amount,
            whole,
            movement_id,
            quantity=quantity,
            unit_price=unit_price,
        )


@router.post("/api/bank-securities/movements", response_model=BankMovementResponse, status_code=201)
def add_bank_movement(
    payload: CreateBankMovementRequest,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
    response: Response,
):
    assert auth.user.id is not None
    with errors.translated():
        result, created = services.create_bank_movement(db, auth.user.id, payload, runtime.bank_issuers)
    if not created:
        response.status_code = 200
    return result


@router.patch("/api/bank-securities/movements/{movement_id}", response_model=BankMovementResponse)
def update_bank_movement(
    movement_id: int,
    payload: UpdateBankMovementRequest,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
):
    assert auth.user.id is not None
    with errors.translated():
        return services.correct_bank_movement(
            db, auth.user.id, movement_id, payload.version, payload, runtime.bank_issuers
        )


@router.delete("/api/bank-securities/movements/{movement_id}", response_model=MessageResponse)
def remove_bank_movement(
    movement_id: int,
    payload: DeleteTradeRequest,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
):
    assert auth.user.id is not None
    with errors.translated():
        services.correct_bank_movement(db, auth.user.id, movement_id, payload.version, None, runtime.bank_issuers)
    return MessageResponse(message="Operação excluída. A posição foi recalculada.")


@router.get("/api/bank-securities/{instrument_id}", response_model=BankSecurityDetailsResponse)
def bank_details(
    instrument_id: int,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: Authenticated,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
):
    """A CDB, RDB, LC, LCI, LCA or LCD."""
    assert auth.user.id is not None
    with errors.translated():
        return details.bank_details(
            db, auth.user.id, instrument_id, runtime.bank_issuers, portfolio_id, investment_account_id
        )
