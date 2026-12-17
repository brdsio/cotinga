"""Investment funds and pension plans (CVM's registry and quotas)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response

from ..dependencies import AppRuntime, Authenticated, CsrfProtected, DatabaseSession, TrustedOrigin
from ..funds import details, services
from ..investments.evolution import instrument_returns
from ..models import Movement
from ..schemas import (
    CreateFundMovementRequest,
    DeleteTradeRequest,
    FundAvailableResponse,
    FundDetailsResponse,
    FundMovementResponse,
    FundQuoteResponse,
    FundSearchResponse,
    FundTaxRegimeRequest,
    MessageResponse,
    RedemptionTermsRequest,
    RedemptionTermsResponse,
    UpdateFundMovementRequest,
)
from .common import DomainErrors

router = APIRouter(tags=["funds"])
errors = DomainErrors(services.FundNotFound, services.FundConflict)
KEY = Query(min_length=14, max_length=40)


@router.get("/api/funds/search", response_model=FundSearchResponse)
def search_funds(
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: Authenticated,
    q: str = Query("", max_length=120),
    product: Literal["fund", "pension"] = "fund",
    held: bool = False,
):
    """Funds of CVM's registry by name or CNPJ: only pension funds for a
    pension plan, and never them for a fund. ``held``: only those the
    investor holds quotas of (a redemption), even before anything is
    typed."""
    assert auth.user.id is not None
    if held:
        return FundSearchResponse(
            ready=True, items=services.held_funds(db, auth.user.id, product == "pension", q.strip())
        )
    if len(q.strip()) < 2:
        raise HTTPException(422, "Digite ao menos dois caracteres.")
    data = runtime.fund_data
    ready = data.registry_path.exists()
    if not ready and runtime.sync_enabled:
        background.add_task(data.ensure_registry)
    if runtime.sync_enabled and data.fip is not None and not data.fip.ready():
        background.add_task(data.ensure_fip)
    # The FIPs' reports have a registry of their own.
    searchable = ready or (product == "fund" and data.fip is not None and data.fip.ready())
    items = data.search(q, pension=product == "pension") if searchable else []
    return FundSearchResponse(ready=ready, items=[services.search_item(item) for item in items])


@router.get("/api/funds/quote", response_model=FundQuoteResponse)
def fund_quote(
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: Authenticated,
    key: str = KEY,
    day: date = Query(alias="date"),
):
    """CVM's quota of a day, to suggest it in the form."""
    with errors.translated():
        return services.fund_quote(db, runtime.fund_data, key, day, download=runtime.sync_enabled)


@router.get("/api/funds/last-quote", response_model=FundQuoteResponse)
def fund_last_quote(db: DatabaseSession, runtime: AppRuntime, auth: Authenticated, key: str = KEY):
    """The fund's last quota: the last day the form can take."""
    with errors.translated():
        return services.fund_last_quote(db, runtime.fund_data, key, download=runtime.sync_enabled)


@router.get("/api/funds/available", response_model=FundAvailableResponse)
def fund_available(
    db: DatabaseSession,
    auth: Authenticated,
    portfolio_id: int,
    investment_account_id: int,
    key: str = KEY,
    day: date = Query(alias="date"),
    plan: Literal["PGBL", "VGBL"] | None = None,
    regime: Literal["regressive", "progressive"] | None = None,
    quota: Decimal | None = Query(default=None, gt=0, max_digits=30, decimal_places=12),
    amount: Decimal | None = Query(default=None, gt=0, max_digits=24, decimal_places=2),
    redeem_all: bool = False,
    movement_id: int | None = None,
):
    """Quotas a redemption can take that day, for "Resgatar tudo", and the
    tax it would withhold, to fill "IR retido"."""
    assert auth.user.id is not None
    with errors.translated():
        return services.fund_available(
            db,
            auth.user.id,
            key,
            portfolio_id,
            investment_account_id,
            plan,
            day,
            regime,
            quota,
            amount,
            redeem_all,
            movement_id,
        )


@router.post("/api/funds/movements", response_model=FundMovementResponse, status_code=201)
def add_fund_movement(
    payload: CreateFundMovementRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
    response: Response,
):
    assert auth.user.id is not None
    with errors.translated():
        result, created = services.create_fund_movement(db, auth.user.id, payload, runtime.fund_data)
    if not created:
        response.status_code = 200
    if created and runtime.sync_enabled:
        runtime.schedule_sync(background, db, result.instrument_id)
    return result


@router.patch("/api/funds/movements/{movement_id}", response_model=FundMovementResponse)
def update_fund_movement(
    movement_id: int,
    payload: UpdateFundMovementRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
):
    assert auth.user.id is not None
    before = db.get(Movement, movement_id)
    previous = before.instrument_id if before is not None and before.user_id == auth.user.id else None
    with errors.translated():
        result = services.correct_fund_movement(
            db, auth.user.id, movement_id, payload.version, payload, runtime.fund_data
        )
    if runtime.sync_enabled:
        runtime.schedule_sync(background, db, result.instrument_id)
        if previous is not None and previous != result.instrument_id:
            # Moved to another fund: a FIP's series repeated its quota.
            runtime.schedule_sync(background, db, previous)
    return result


@router.delete("/api/funds/movements/{movement_id}", response_model=MessageResponse)
def remove_fund_movement(
    movement_id: int,
    payload: DeleteTradeRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
):
    assert auth.user.id is not None
    movement = db.get(Movement, movement_id)
    instrument_id = movement.instrument_id if movement is not None and movement.user_id == auth.user.id else None
    with errors.translated():
        services.correct_fund_movement(db, auth.user.id, movement_id, payload.version, None, runtime.fund_data)
    if instrument_id is not None and runtime.sync_enabled:
        # A FIP's series repeats its movements' quotas before the first report.
        runtime.schedule_sync(background, db, instrument_id)
    return MessageResponse(message="Movimentação excluída. A posição foi recalculada.")


@router.get("/api/funds/{instrument_id}", response_model=FundDetailsResponse)
def fund_details(
    instrument_id: int,
    db: DatabaseSession,
    auth: Authenticated,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
):
    assert auth.user.id is not None
    with errors.translated():
        return details.fund_details(
            db, auth.user.id, instrument_id, portfolio_id, investment_account_id, returns=instrument_returns
        )


@router.put("/api/funds/{instrument_id}/redemption-terms", response_model=RedemptionTermsResponse)
def save_redemption_terms(
    instrument_id: int, payload: RedemptionTermsRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin
):
    """The fund's redemption terms as the investor knows them: they prevail over CVM's."""
    assert auth.user.id is not None
    with errors.translated():
        return services.set_redemption_terms(db, auth.user.id, instrument_id, payload)


@router.delete("/api/funds/{instrument_id}/redemption-terms", response_model=MessageResponse)
def remove_redemption_terms(instrument_id: int, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin):
    assert auth.user.id is not None
    with errors.translated():
        services.clear_redemption_terms(db, auth.user.id, instrument_id)
    return MessageResponse(message="Prazo de resgate da CVM restabelecido.")


@router.put("/api/funds/{instrument_id}/tax-regime", response_model=MessageResponse)
def save_tax_regime(
    instrument_id: int, payload: FundTaxRegimeRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin
):
    """The fund's tax table as the investor knows it: it prevails over the registry's."""
    assert auth.user.id is not None
    with errors.translated():
        services.set_tax_regime(db, auth.user.id, instrument_id, payload)
    return MessageResponse(message="Regime de tributação salvo. A posição foi recalculada.")
