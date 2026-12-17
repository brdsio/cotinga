"""Portfolios, investment accounts and the positions they hold."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException
from sqlmodel import Session, select

from ..core.catalog import aliases_list
from ..core.errors import ResourceNotFoundError
from ..core.portfolio import (
    DuplicatePortfolioNameError,
    accounts_for_user,
    add_account,
    create_portfolio,
    edit_account,
    portfolios_for_user,
    rename_portfolio,
    visible_institutions,
)
from ..dependencies import Authenticated, CsrfProtected, DatabaseSession, TrustedOrigin
from ..investments.movements import SEGMENTS, movements_for_user
from ..investments.positions import closed_positions_for_user, has_closed_positions, positions_for_user
from ..models import (
    BANK_MARKET,
    DEBENTURE_MARKET,
    LISTED_MOVEMENTS,
    SECURITIZED_MARKET,
    Institution,
    Instrument,
    InvestmentAccount,
    Movement,
    User,
)
from ..schemas import (
    ClosedPositionResponse,
    ClosedPositionsExistResponse,
    CreateAccountRequest,
    InstitutionResponse,
    InvestmentAccountResponse,
    InvestmentClassResponse,
    MovementListItemResponse,
    PortfolioItemResponse,
    PortfolioNameRequest,
    PortfolioResponse,
    PositionResponse,
    UpdateAccountRequest,
)
from .common import unprocessable

CREDIT_MARKETS = (BANK_MARKET, DEBENTURE_MARKET, SECURITIZED_MARKET)

router = APIRouter(tags=["portfolio"])


def _institution(item: Institution) -> InstitutionResponse:
    return InstitutionResponse(
        id=item.id,
        name=item.name,
        aliases=aliases_list(item.search_aliases),
        default_currency=item.default_currency,
        is_custom=item.owner_user_id is not None,
        tax_id=item.tax_id,
    )


def _account(item: InvestmentAccount, institutions: dict[str, Institution]) -> InvestmentAccountResponse:
    institution = institutions.get(item.institution_id) if item.institution_id else None
    return InvestmentAccountResponse(
        id=item.id,
        institution=_institution(institution) if institution else None,
        default_currency=item.default_currency,
        nickname=item.nickname,
        created_at=item.created_at,
    )


def overview_of(db: Session, user: User) -> PortfolioResponse:
    assert user.id is not None
    institutions = visible_institutions(db, user.id)
    by_id = {x.id: x for x in institutions}
    return PortfolioResponse(
        portfolios=[PortfolioItemResponse.model_validate(x) for x in portfolios_for_user(db, user.id)],
        institutions=[_institution(x) for x in institutions],
        accounts=[_account(x, by_id) for x in accounts_for_user(db, user.id)],
    )


@router.get("/api/portfolio", response_model=PortfolioResponse)
def overview(db: DatabaseSession, auth: Authenticated):
    return overview_of(db, auth.user)


@router.post("/api/portfolios", response_model=PortfolioItemResponse, status_code=201)
def add_portfolio(payload: PortfolioNameRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin):
    assert auth.user.id is not None
    try:
        return create_portfolio(db, auth.user.id, payload.name)
    except DuplicatePortfolioNameError as exc:
        raise HTTPException(409, "Já existe um portfólio com este nome.") from exc


@router.patch("/api/portfolios/{portfolio_id}", response_model=PortfolioItemResponse)
def update_portfolio(
    portfolio_id: int, payload: PortfolioNameRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin
):
    assert auth.user.id is not None
    try:
        return rename_portfolio(db, auth.user.id, portfolio_id, payload.name)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except DuplicatePortfolioNameError as exc:
        raise HTTPException(409, "Já existe um portfólio com este nome.") from exc


@router.post("/api/accounts", response_model=InvestmentAccountResponse, status_code=201)
def create_account(payload: CreateAccountRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin):
    assert auth.user.id is not None
    try:
        item = add_account(db, auth.user.id, payload)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise unprocessable(exc) from exc
    return next(x for x in overview_of(db, auth.user).accounts if x.id == item.id)


@router.patch("/api/accounts/{account_id}", response_model=InvestmentAccountResponse)
def update_account(
    account_id: int, payload: UpdateAccountRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin
):
    assert auth.user.id is not None
    try:
        item = edit_account(db, auth.user.id, account_id, payload)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise unprocessable(exc) from exc
    return next(x for x in overview_of(db, auth.user).accounts if x.id == item.id)


@router.get("/api/positions", response_model=list[PositionResponse])
def positions(db: DatabaseSession, auth: Authenticated, portfolio_id: int | None = None):
    assert auth.user.id is not None
    try:
        return positions_for_user(db, auth.user.id, portfolio_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/positions/closed/exists", response_model=ClosedPositionsExistResponse)
def closed_positions_exist(db: DatabaseSession, auth: Authenticated, portfolio_id: int | None = None):
    """Whether the investments list has closed positions to show, without building the list."""
    assert auth.user.id is not None
    try:
        return ClosedPositionsExistResponse(exists=has_closed_positions(db, auth.user.id, portfolio_id))
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/positions/closed", response_model=list[ClosedPositionResponse])
def closed_positions(db: DatabaseSession, auth: Authenticated, portfolio_id: int | None = None):
    assert auth.user.id is not None
    try:
        return closed_positions_for_user(db, auth.user.id, portfolio_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/movements/exists", response_model=ClosedPositionsExistResponse)
def movements_exist(db: DatabaseSession, auth: Authenticated, listed: bool = False, credit: bool = False):
    """Whether the user has recorded any movement: the menu offers "Evolução"
    once there is one, "Imposto de renda" once there is a B3 trade
    (``listed``: funds and pension plans are taxed at source) and
    "Garantias" once there is private fixed income (``credit``: bank titles,
    debentures, CRI and CRA)."""
    assert auth.user.id is not None
    query = select(Movement.id).where(Movement.user_id == auth.user.id)
    if listed:
        query = query.where(Movement.movement_type.in_(LISTED_MOVEMENTS))
    if credit:
        query = query.join(Instrument, Instrument.id == Movement.instrument_id).where(
            Instrument.market.in_(CREDIT_MARKETS)
        )
    movement = db.exec(query.limit(1)).first()
    return ClosedPositionsExistResponse(exists=movement is not None)


@router.get("/api/movements", response_model=list[MovementListItemResponse])
def movements(
    db: DatabaseSession,
    auth: Authenticated,
    start: date | None = None,
    end: date | None = None,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
):
    """The movements of every class in the period, newest first: what is
    already recorded, so the same operation is not recorded twice."""
    assert auth.user.id is not None
    if start is not None and end is not None and start > end:
        raise HTTPException(422, "A data inicial é depois da final.")
    try:
        return movements_for_user(db, auth.user.id, start, end, portfolio_id, investment_account_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/investments/{instrument_id}", response_model=InvestmentClassResponse)
def investment_class(instrument_id: int, db: DatabaseSession, auth: Authenticated):
    """Which class an investment of the user is, and where its details are:
    every investment's page is /investments/{id}, whatever the class."""
    assert auth.user.id is not None
    instrument = db.exec(
        select(Instrument)
        .join(Movement, Movement.instrument_id == Instrument.id)
        .where(
            Instrument.id == instrument_id,
            Movement.user_id == auth.user.id,
            Movement.deleted_at.is_(None),
        )
        .limit(1)
    ).first()
    if instrument is None or instrument.asset_class not in SEGMENTS:
        raise HTTPException(status_code=404, detail="Investimento não encontrado.")
    return InvestmentClassResponse(
        instrument_id=instrument_id,
        asset_class=instrument.asset_class,
        segment=SEGMENTS[instrument.asset_class],
    )
