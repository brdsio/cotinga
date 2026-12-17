"""What the investor holds on B3, open and closed, with the distributions
received and the prices it is valued at.

``investments.positions`` puts every class's positions together."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from ..core.decimals import financial_precision
from ..core.errors import ResourceNotFoundError
from ..market.data import sync_record
from ..models import (
    LISTED_MOVEMENTS,
    CorporateAction,
    CorporateActionCredit,
    CurrentQuote,
    DailyPrice,
    Instrument,
    InvestmentAccount,
    Movement,
    Portfolio,
)
from ..schemas import (
    ClosedPositionResponse,
    PositionResponse,
    SyncStateResponse,
)
from .analytics import (
    instrument_actions,
    recognize_distributions,
)
from .ledger import (
    aggregate,
    normalized_price,
    quantity_factor,
    replay,
    units_today,
)


def _distributions_received(
    db: Session,
    user_id: int,
    instrument_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
) -> Decimal:
    """Distributions credited to the investor up to today, in the scope."""
    query = (
        select(CorporateActionCredit)
        .join(CorporateAction, CorporateAction.id == CorporateActionCredit.corporate_action_id)
        .join(Portfolio, Portfolio.id == CorporateActionCredit.portfolio_id)
        .where(
            Portfolio.user_id == user_id,
            CorporateAction.instrument_id == instrument_id,
            CorporateActionCredit.credited_date <= date.today(),
            CorporateActionCredit.reconciliation_status != "automatic_pending",
        )
    )
    if portfolio_id is not None:
        query = query.where(CorporateActionCredit.portfolio_id == portfolio_id)
    if investment_account_id is not None:
        query = query.where(CorporateActionCredit.investment_account_id == investment_account_id)
    return sum((credit.amount for credit in db.exec(query).all()), Decimal("0"))


def latest_instrument_prices(db: Session, instrument_id: int) -> tuple[DailyPrice | None, CurrentQuote | None]:
    price = db.exec(
        select(DailyPrice)
        .where(DailyPrice.instrument_id == instrument_id)
        .order_by(DailyPrice.trading_date.desc())
        .limit(1)
    ).first()
    quote = db.exec(select(CurrentQuote).where(CurrentQuote.instrument_id == instrument_id)).one_or_none()
    current = quote if quote and (price is None or quote.quoted_at.date() >= price.trading_date) else None
    return price, current


def valuation_prices(db: Session, instrument_id: int, price, current):
    actions = instrument_actions(db, instrument_id)
    close = normalized_price(price, actions, date.today())[0] if price else None
    quote = current.price / quantity_factor(actions, current.quoted_at.date(), date.today()) if current else None
    return close, quote


@financial_precision()
def listed_positions(
    db: Session,
    user_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    instrument_id: int | None = None,
) -> list[PositionResponse]:
    query = select(Movement).where(
        Movement.user_id == user_id, Movement.deleted_at.is_(None), Movement.movement_type.in_(LISTED_MOVEMENTS)
    )
    if portfolio_id is not None:
        owned = db.exec(
            select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)
        ).one_or_none()
        if owned is None:
            raise ResourceNotFoundError("Portfólio não encontrado.")
        query = query.where(Movement.portfolio_id == portfolio_id)
    if investment_account_id is not None:
        owned = db.exec(
            select(InvestmentAccount).where(
                InvestmentAccount.id == investment_account_id, InvestmentAccount.user_id == user_id
            )
        ).one_or_none()
        if owned is None:
            raise ResourceNotFoundError("Plataforma não encontrada.")
        query = query.where(Movement.investment_account_id == investment_account_id)
    if instrument_id is not None:
        query = query.where(Movement.instrument_id == instrument_id)
    trades = db.exec(query.order_by(Movement.instrument_id, Movement.movement_date, Movement.id)).all()
    grouped: dict[int, list[Movement]] = {}
    for trade in trades:
        grouped.setdefault(trade.instrument_id, []).append(trade)
    result: list[PositionResponse] = []
    for listed_id, items in grouped.items():
        instrument = db.get(Instrument, listed_id)
        assert instrument
        actions = instrument_actions(db, listed_id)
        holding = aggregate(replay(items, actions, date.today()))
        quantity, cost = holding.quantity, holding.cost
        if quantity == 0:
            continue
        price, current = latest_instrument_prices(db, listed_id)
        close, current_price = valuation_prices(db, listed_id, price, current)
        sync = sync_record(db, listed_id)
        sync_response = SyncStateResponse(
            status=sync.status if sync else "pending",
            covered_from=sync.covered_from if sync else None,
            covered_through=sync.covered_through if sync else None,
            last_error=sync.last_error if sync else None,
            last_success_at=sync.last_success_at if sync else None,
            stage=sync.stage if sync else None,
            stage_detail=sync.stage_detail if sync else None,
            progress_done=sync.progress_done if sync else None,
            progress_total=sync.progress_total if sync else None,
        )
        recognize_distributions(db, user_id, listed_id)
        distributions = _distributions_received(db, user_id, listed_id, portfolio_id, investment_account_id)
        valuation = current_price if current_price is not None else close
        # The session of the quote: its day on the exchange, not in UTC.
        valuation_day = (
            current.quoted_at.astimezone(ZoneInfo("America/Sao_Paulo")).date()
            if current
            else price.trading_date
            if price
            else None
        )
        previous = (
            db.exec(
                select(DailyPrice)
                .where(DailyPrice.instrument_id == listed_id, DailyPrice.trading_date < valuation_day)
                .order_by(DailyPrice.trading_date.desc())
                .limit(1)
            ).first()
            if valuation_day
            else None
        )
        previous_close = normalized_price(previous, actions, date.today())[0] if previous else None
        daily_change = (
            valuation - previous_close
            if valuation is not None and previous_close is not None and previous_close > 0
            else None
        )
        result.append(
            PositionResponse(
                opened_on=min(item.movement_date for item in items),
                instrument_id=listed_id,
                ticker=instrument.ticker,
                market=instrument.market,
                quantity=quantity,
                acquisition_cost=cost,
                last_close=close,
                last_trading_date=price.trading_date if price else None,
                market_value=quantity * close if close is not None else None,
                current_price=current_price,
                current_price_time=current.quoted_at if current else None,
                current_price_updated_at=current.updated_at if current else None,
                current_market_value=quantity * current_price if current_price is not None else None,
                currency=instrument.currency,
                sync=sync_response,
                economic_result=holding.realized + quantity * valuation - cost + distributions
                if valuation is not None
                else None,
                net_purchases=holding.purchases,
                distributions_accounted=distributions,
                realized_result=holding.realized,
                daily_change=daily_change,
                daily_change_percentage=daily_change / previous_close if daily_change is not None else None,
                daily_change_date=valuation_day,
            )
        )
    return result


def closed_instruments(db: Session, user_id: int, portfolio_id: int | None = None):
    """Instruments with history but no units left in any platform of the
    scope, one at a time: (instrument id, movements, active events, holdings).
    Listed assets only: funds have ``funds.services.fund_closed_positions``."""
    query = select(Movement).where(
        Movement.user_id == user_id, Movement.deleted_at.is_(None), Movement.movement_type.in_(LISTED_MOVEMENTS)
    )
    if portfolio_id is not None:
        if (
            db.exec(select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)).one_or_none()
            is None
        ):
            raise ResourceNotFoundError("Portfólio não encontrado.")
        query = query.where(Movement.portfolio_id == portfolio_id)
    grouped: dict[int, list[Movement]] = {}
    for movement in db.exec(query).all():
        grouped.setdefault(movement.instrument_id, []).append(movement)
    for instrument_id, items in grouped.items():
        actions = instrument_actions(db, instrument_id)
        groups = replay(items, actions, date.today())
        if all(holding.quantity == 0 for holding in groups.values()):
            yield instrument_id, items, actions, groups


@financial_precision()
def listed_closed_positions(db: Session, user_id: int, portfolio_id: int | None = None) -> list[ClosedPositionResponse]:
    """Closed positions with what was realized: sales minus purchases (fees
    included, average cost), plus distributions received while open."""
    closed: list[ClosedPositionResponse] = []
    for instrument_id, items, actions, groups in closed_instruments(db, user_id, portfolio_id):
        instrument = db.get(Instrument, instrument_id)
        assert instrument
        holding = aggregate(groups)
        distributions = _distributions_received(db, user_id, instrument_id, portfolio_id)

        # Averages in today's units, like the chart and the history; a 10:1
        # split between purchase and sale would otherwise mix two unit bases.
        def today_units(item: Movement, actions=actions) -> Decimal:
            return units_today(item.quantity, actions, item.movement_date, date.today())

        bought = sum((today_units(item) for item in items if item.movement_type == "buy"), Decimal("0"))
        sold = sum((today_units(item) for item in items if item.movement_type == "sell"), Decimal("0"))
        closed.append(
            ClosedPositionResponse(
                instrument_id=instrument_id,
                ticker=instrument.ticker,
                currency=instrument.currency,
                opened_on=min(item.movement_date for item in items),
                closed_on=max(item.movement_date for item in items),
                purchases=holding.purchases,
                sales=holding.sales,
                average_purchase_price=(holding.purchases / bought).quantize(Decimal("0.0001")) if bought else None,
                average_sale_price=(holding.sales / sold).quantize(Decimal("0.0001")) if sold else None,
                distributions=distributions,
                result=holding.realized + distributions,
                short=min(items, key=lambda item: (item.movement_date, item.id)).movement_type == "sell",
            )
        )
    return closed
