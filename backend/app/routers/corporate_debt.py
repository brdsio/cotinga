"""Corporate debt: debentures (SND, ANBIMA), CRI and CRA (CVM)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Query, Response

from ..corporate_debt import details, services
from ..dependencies import AppRuntime, Authenticated, CsrfProtected, DatabaseSession, TrustedOrigin
from ..investments.evolution import instrument_returns
from ..schemas import (
    CorporateAvailableResponse,
    CorporateDebtDetailsResponse,
    CorporateMovementResponse,
    CorporateQuoteResponse,
    CorporateSearchResponse,
    CreateCorporateMovementRequest,
    DeleteTradeRequest,
    MessageResponse,
    UpdateCorporateMovementRequest,
)
from .common import DomainErrors

router = APIRouter(tags=["corporate-debt"])
errors = DomainErrors(services.CorporateNotFound, services.CorporateConflict)
CODE = Query(min_length=4, max_length=24)


@router.get("/api/corporate-debt/search", response_model=CorporateSearchResponse)
def search_corporate_debt(
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: Authenticated,
    kind: Literal["debenture", "securitized"],
    q: str = Query("", max_length=120),
    held: bool = False,
):
    """Debentures of the SND by code, issuer or ISIN (``kind=debenture``);
    CRI and CRA of CVM's monthly reports by CETIP code, ISIN or securitizer
    (``kind=securitized``). ``held``: only those the investor holds (a
    sale), even before anything is typed."""
    assert auth.user.id is not None
    if held:
        return CorporateSearchResponse(ready=True, items=services.held_titles(db, auth.user.id, kind))
    data = runtime.corporate_data
    if kind == "debenture":
        ready = data.ready
        if not ready and runtime.sync_enabled:
            background.add_task(data.ensure_registry)
        items = [services.debenture_item(item) for item in data.search_debentures(q)] if ready else []
    else:
        ready = data.securitized_ready
        if not ready and runtime.sync_enabled:
            background.add_task(data.ensure_securitized)
        items = [services.securitized_item(item) for item in data.search_securitized(q)] if ready else []
    return CorporateSearchResponse(ready=ready, items=items)


@router.get("/api/corporate-debt/quote", response_model=CorporateQuoteResponse)
def corporate_quote(
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: Authenticated,
    kind: Literal["debenture", "securitized"],
    code: str = CODE,
    day: date = Query(alias="date"),
):
    """A price to suggest in the form: ANBIMA's indicative or the SND's curve
    (debenture), the series' value per certificate in CVM's report (CRI, CRA)."""
    with errors.translated():
        return services.corporate_quote(db, runtime.corporate_data, kind, code, day)


@router.get("/api/corporate-debt/available", response_model=CorporateAvailableResponse)
def corporate_available(
    db: DatabaseSession,
    auth: Authenticated,
    kind: Literal["debenture", "securitized"],
    portfolio_id: int,
    investment_account_id: int,
    code: str = CODE,
    day: date = Query(alias="date"),
    price: Decimal | None = Query(default=None, gt=0, max_digits=24, decimal_places=8),
    quantity: Decimal | None = Query(default=None, gt=0, max_digits=24, decimal_places=8),
    sell_all: bool = False,
    movement_id: int | None = None,
):
    assert auth.user.id is not None
    with errors.translated():
        return services.corporate_available(
            db,
            auth.user.id,
            kind,
            code,
            portfolio_id,
            investment_account_id,
            day,
            price,
            quantity,
            sell_all,
            movement_id,
        )


@router.post("/api/corporate-debt/movements", response_model=CorporateMovementResponse, status_code=201)
def add_corporate_movement(
    payload: CreateCorporateMovementRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
    response: Response,
):
    assert auth.user.id is not None
    with errors.translated():
        result, created = services.create_corporate_movement(db, auth.user.id, payload, runtime.corporate_data)
    if not created:
        response.status_code = 200
    if created and runtime.sync_enabled:
        runtime.schedule_sync(background, db, result.instrument_id)
    return result


@router.patch("/api/corporate-debt/movements/{movement_id}", response_model=CorporateMovementResponse)
def update_corporate_movement(
    movement_id: int,
    payload: UpdateCorporateMovementRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
):
    assert auth.user.id is not None
    with errors.translated():
        result = services.correct_corporate_movement(
            db, auth.user.id, movement_id, payload.version, payload, runtime.corporate_data
        )
    if runtime.sync_enabled:
        runtime.schedule_sync(background, db, result.instrument_id)
    return result


@router.delete("/api/corporate-debt/movements/{movement_id}", response_model=MessageResponse)
def remove_corporate_movement(
    movement_id: int,
    payload: DeleteTradeRequest,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
):
    assert auth.user.id is not None
    with errors.translated():
        services.correct_corporate_movement(
            db, auth.user.id, movement_id, payload.version, None, runtime.corporate_data
        )
    return MessageResponse(message="Operação excluída. A posição foi recalculada.")


@router.get("/api/corporate-debt/{instrument_id}", response_model=CorporateDebtDetailsResponse)
def corporate_details(
    instrument_id: int,
    db: DatabaseSession,
    auth: Authenticated,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
):
    """A debenture, CRI or CRA."""
    assert auth.user.id is not None
    with errors.translated():
        return details.corporate_details(
            db, auth.user.id, instrument_id, portfolio_id, investment_account_id, returns=instrument_returns
        )
