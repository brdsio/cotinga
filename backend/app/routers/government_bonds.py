"""Tesouro Direto bonds (Tesouro Transparente's prices and events)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Query, Response

from ..dependencies import AppRuntime, Authenticated, CsrfProtected, DatabaseSession, TrustedOrigin
from ..government_bonds import details, services
from ..investments.evolution import instrument_returns
from ..schemas import (
    BondAvailableResponse,
    BondMovementResponse,
    BondQuoteResponse,
    BondSearchResponse,
    CreateBondMovementRequest,
    DeleteTradeRequest,
    GovernmentBondDetailsResponse,
    MessageResponse,
    UpdateBondMovementRequest,
)
from .common import DomainErrors

router = APIRouter(tags=["government-bonds"])
errors = DomainErrors(services.BondNotFound, services.BondConflict)
CODE = Query(min_length=10, max_length=24)


@router.get("/api/government-bonds/search", response_model=BondSearchResponse)
def search_bonds(
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: Authenticated,
    q: str = Query("", max_length=120),
    held: bool = False,
):
    """Tesouro Direto's bonds by name, year or code ("ipca 2035", "ntn-b"),
    those still offered first. ``held``: only those the investor holds (a
    sale), even before anything is typed."""
    assert auth.user.id is not None
    if held:
        return BondSearchResponse(ready=True, items=services.held_bonds(db, auth.user.id, q.strip()))
    data = runtime.tesouro_data
    ready = data.ready
    if not ready and runtime.sync_enabled:
        background.add_task(data.ensure)
    latest = data.through() if ready else None
    items = data.search(q) if ready else []
    return BondSearchResponse(ready=ready, items=[services.search_item(item, latest) for item in items])


@router.get("/api/government-bonds/quote", response_model=BondQuoteResponse)
def bond_quote(
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: Authenticated,
    code: str = CODE,
    day: date = Query(alias="date"),
    side: Literal["buy", "sell"] = "buy",
):
    """The Treasury's prices of a day, to suggest one in the form: the buy
    price for a purchase, the sell price for a sale."""
    with errors.translated():
        return services.bond_quote(db, runtime.tesouro_data, code, day, side)


@router.get("/api/government-bonds/available", response_model=BondAvailableResponse)
def bond_available(
    db: DatabaseSession,
    auth: Authenticated,
    portfolio_id: int,
    investment_account_id: int,
    code: str = CODE,
    day: date = Query(alias="date"),
    price: Decimal | None = Query(default=None, gt=0, max_digits=24, decimal_places=8),
    quantity: Decimal | None = Query(default=None, gt=0, max_digits=24, decimal_places=8),
    amount: Decimal | None = Query(default=None, gt=0, max_digits=24, decimal_places=2),
    sell_all: bool = False,
    movement_id: int | None = None,
):
    """Bonds a sale can take that day, for "Vender tudo", and the IR, IOF
    and custody fee it would withhold, to fill the form."""
    assert auth.user.id is not None
    with errors.translated():
        return services.bond_available(
            db,
            auth.user.id,
            code,
            portfolio_id,
            investment_account_id,
            day,
            price,
            quantity,
            amount,
            sell_all,
            movement_id,
        )


@router.post("/api/government-bonds/movements", response_model=BondMovementResponse, status_code=201)
def add_bond_movement(
    payload: CreateBondMovementRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
    response: Response,
):
    assert auth.user.id is not None
    with errors.translated():
        result, created = services.create_bond_movement(db, auth.user.id, payload, runtime.tesouro_data)
    if not created:
        response.status_code = 200
    if created and runtime.sync_enabled:
        runtime.schedule_sync(background, db, result.instrument_id)
    return result


@router.patch("/api/government-bonds/movements/{movement_id}", response_model=BondMovementResponse)
def update_bond_movement(
    movement_id: int,
    payload: UpdateBondMovementRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
):
    assert auth.user.id is not None
    with errors.translated():
        result = services.correct_bond_movement(
            db, auth.user.id, movement_id, payload.version, payload, runtime.tesouro_data
        )
    if runtime.sync_enabled:
        runtime.schedule_sync(background, db, result.instrument_id)
    return result


@router.delete("/api/government-bonds/movements/{movement_id}", response_model=MessageResponse)
def remove_bond_movement(
    movement_id: int,
    payload: DeleteTradeRequest,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
):
    assert auth.user.id is not None
    with errors.translated():
        services.correct_bond_movement(db, auth.user.id, movement_id, payload.version, None, runtime.tesouro_data)
    return MessageResponse(message="Operação excluída. A posição foi recalculada.")


@router.get("/api/government-bonds/{instrument_id}", response_model=GovernmentBondDetailsResponse)
def bond_details(
    instrument_id: int,
    db: DatabaseSession,
    auth: Authenticated,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
):
    assert auth.user.id is not None
    with errors.translated():
        return details.bond_details(
            db, auth.user.id, instrument_id, portfolio_id, investment_account_id, returns=instrument_returns
        )
