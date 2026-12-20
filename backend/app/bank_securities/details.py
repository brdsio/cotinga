"""The details page of a bank-issued title: the summary, the applications
marked to the curve and the history."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlmodel import Session

from ..core.asset_movements import tidy
from ..core.decimals import financial_precision
from ..models import (
    Instrument,
    Movement,
)
from ..schemas import (
    BankLotResponse,
    BankMaturityResponse,
    BankSecurityDetailsResponse,
    BankSummaryResponse,
)
from ..sources.bank_issuers import STATUS_NAMES, BankIssuers, Issuer
from . import ledger as ledger_module
from .ledger import (
    BUY,
    PRODUCT_NAMES,
    REDEEM_ALL,
    BankLedger,
    BankTerms,
    figures,
    rate_label,
    replay,
)
from .services import (
    CENTS,
    ONE,
    ZERO,
    BankNotFound,
    _days,
    _price_day,
    _returns,
    bank_position,
    curve,
    is_bank,
    issuer_item,
    issuer_of,
    liquidated_on,
    movement_response,
    terms_of,
    user_movements,
)


@financial_precision()
def bank_details(
    db: Session,
    user_id: int,
    instrument_id: int,
    issuers: BankIssuers | None,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    today: date | None = None,
) -> BankSecurityDetailsResponse:
    today = today or date.today()
    instrument = db.get(Instrument, instrument_id)
    if not is_bank(instrument):
        raise BankNotFound("Título não encontrado.")
    movements = user_movements(db, user_id, instrument_id, portfolio_id, investment_account_id)
    if not movements:
        raise BankNotFound("Investimento não encontrado neste contexto.")
    terms = terms_of(instrument)
    first = movements[0].movement_date
    rates = curve(db, first, today)
    through = _price_day(terms, rates, movements, today)
    value_day = min(through, terms.maturity)
    days = _days(movements, terms, rates, through)
    state = replay(movements, terms, rates, through, days=days, liquidated_on=liquidated_on(instrument))
    lots = []
    for lot in state.open_lots():
        value = state.value_of(lot, value_day)
        part = figures(terms, lot.day, today, value, lot.cost)
        lots.append(
            BankLotResponse(
                movement_id=lot.movement.id,
                portfolio_id=lot.movement.portfolio_id,
                investment_account_id=lot.movement.investment_account_id,
                date=lot.day,
                amount=(lot.movement.quantity * lot.movement.unit_price).quantize(CENTS),
                cost=lot.cost,
                days=(today - lot.day).days,
                value=value,
                quantity=lot.quantity,
                unit_price=lot.movement.unit_price if lot.quantity is not None else None,
                gain=part.gain,
                gain_percentage=part.gain / lot.cost if lot.cost else None,
                rate=part.rate,
                purchase_rate=lot.rate if terms.by_unit else None,
                purchase_rate_label=rate_label(terms.indexer, lot.rate) if terms.by_unit else None,
                rate_bracket=part.bracket,
                tax=part.tax,
                iof=part.iof,
                net_value=part.net,
            )
        )
    value = sum((lot.value for lot in lots), ZERO)
    cost = state.cost
    tax = sum((lot.tax for lot in lots), ZERO)
    iof = sum((lot.iof for lot in lots), ZERO)
    unrealized = value - cost
    result = state.realized + unrealized
    projected = None
    if state.open_lots() and terms.maturity > today:
        # Each lot by its own rate (by unit, the purchase's).
        futures: dict[Decimal, Decimal] = {}
        projected = ZERO
        for lot in state.open_lots():
            if lot.rate not in futures:
                futures[lot.rate] = rates.index(terms.at(lot.rate), value_day, terms.maturity)[terms.maturity]
            projected += state.value_of(lot, value_day) * futures[lot.rate]
    gross_return, net_return = _returns(state, days)
    summary = BankSummaryResponse(
        cost=cost,
        value=value,
        value_date=value_day,
        unrealized=unrealized,
        realized=state.realized,
        result=result,
        result_percentage=gross_return,
        net_result_percentage=net_return,
        tax=tax,
        iof=iof,
        net_value=value - tax - iof,
        purchases=state.purchases,
        proceeds=state.proceeds,
        taxes_paid=state.taxes,
        projected_maturity_value=projected,
    )
    issuer_then = issuer_of(instrument)
    issuer_now = issuers.issuer(terms.issuer) if issuers is not None else None
    current = (
        issuer_now
        or issuer_then
        or Issuer(
            code=terms.issuer,
            name=terms.issuer_name,
            segment=None,
            sr=None,
            status=None,
            financial_conglomerate=None,
            prudential_conglomerate=None,
            leader=None,
            period="",
        )
    )
    limitations = rates.missing(terms, first, value_day)
    if state.liquidated_on is not None:
        limitations.append(
            f"Emissor em liquidação extrajudicial desde {state.liquidated_on:%d/%m/%Y}: o título parou de render "
            "nesse dia e passou a valer o que o FGC pagou (a curva do emissor até lá)."
        )
    if state.clamped:
        limitations.append(
            "Há resgate maior que o valor na curva, ou operação depois do vencimento; ele foi limitado ao que havia."
        )
    if issuer_now is not None and issuer_now.status not in (None, "A"):
        limitations.append(
            f'O emissor consta como "{STATUS_NAMES.get(issuer_now.status, issuer_now.status)}" '
            f"no cadastro do Banco Central ({_period_label(issuer_now.period)})."
        )
    then = issuer_item(issuer_then) if issuer_then is not None else None
    if then is not None and issuer_now is not None and then.group == issuer_item(issuer_now).group:
        then = None
    return tidy(
        BankSecurityDetailsResponse(
            instrument_id=instrument_id,
            code=instrument.ticker,
            name=terms.name,
            product=terms.product,
            product_name=PRODUCT_NAMES[terms.product],
            kind=terms.kind,
            indexer=terms.indexer,
            rate=terms.rate,
            rate_label=terms.rate_label,
            maturity=terms.maturity,
            daily_liquidity=terms.daily_liquidity,
            by_unit=terms.by_unit,
            unit_value=ledger_module.unit_value(state, state.open_lots(), value_day),
            exempt=terms.exempt,
            issuer=issuer_item(current),
            issuer_then=then,
            position=bank_position(db, instrument, movements, today, rates),
            movements=[movement_response(m, instrument) for m in reversed(movements)],
            maturities=[
                BankMaturityResponse(
                    date=m.day,
                    portfolio_id=m.portfolio_id,
                    investment_account_id=m.investment_account_id,
                    gross=m.gross,
                    cost=m.cost,
                    tax=m.tax,
                    iof=m.iof,
                    net=m.net,
                )
                for m in state.maturities
            ],
            lots=lots,
            summary=summary,
            matured_on=state.matured_on,
            liquidated_on=state.liquidated_on,
            history=_history(movements, state, days, through, first, terms),
            portfolio_id=portfolio_id,
            investment_account_id=investment_account_id,
            limitations=limitations,
        )
    )


def _period_label(period: str) -> str:
    return f"{period[4:]}/{period[:4]}" if len(period) == 6 else period


# The chart's price: R$ 1.000 applied on the first day, on the curve.
PU_BASE = Decimal("1000")


def _history(
    movements: list[Movement],
    state: BankLedger,
    days: list[date],
    today: date,
    first: date,
    terms: BankTerms,
) -> dict:
    """Points and events in the shape of an investment's history (charts):
    a unit price on the curve (``PU_BASE`` on the first application; a title
    by unit price, its own PU on the issue's curve) and the value each
    business day; applications, redemptions and the maturity in units of
    that price (a title by unit price, at the quantity and PU of each)."""
    # By unit: the first purchase's PU on its day.
    bought = [m for m in movements if m.movement_type == BUY]
    base = bought[0].unit_price / state.index[bought[0].movement_date] if terms.by_unit and bought else PU_BASE

    last = max(state.index, default=None)

    def unit(day: date) -> Decimal | None:
        # After the maturity the curve ends: its last value stands.
        factor = state.unit_index(min(day, last) if last is not None else day)
        return (base * factor).quantize(Decimal("1e-8")) if factor is not None else None

    points = []
    for day in days:
        snapshot = state.snapshots.get(day)
        if snapshot is None:
            continue
        price = unit(day)
        points.append(
            {
                "date": day,
                "price": price,
                "historical_close": price,
                "source_close": price,
                "source": "curve",
                "adjustment_basis": "unadjusted",
                "basis_date": None,
                "quantity": None,
                "cost": snapshot.cost,
                "market_value": snapshot.value,
                "unit_factor": ONE,
                "adjustment_event_ids": [],
                "intraday": False,
                "gap": price is None,
            }
        )
    events = []
    for movement in movements:
        kind = "buy" if movement.movement_type == BUY else "sell"
        amount = (movement.quantity * movement.unit_price).quantize(CENTS)
        if terms.by_unit and movement.movement_type != REDEEM_ALL:
            price, units = movement.unit_price, movement.quantity
        else:
            price = unit(movement.movement_date) or base
            units = amount / price
        events.append(
            {
                "id": f"movement:{movement.id}",
                "trade_id": movement.id,
                "type": kind,
                "date": movement.movement_date,
                "history_date": movement.movement_date,
                "observation_date": movement.movement_date,
                "quantity": units,
                "unit_price": price,
                "fees": movement.fees,
                "unit_factor": ONE,
                "adjustment_action_ids": [],
                "adjusted_quantity": units,
                "adjusted_unit_price": price,
                "position_closed": movement.movement_type == REDEEM_ALL,
                "day_trade": False,
                "amount": amount,
                "investment_account_id": movement.investment_account_id,
                "portfolio_id": movement.portfolio_id,
            }
        )
    for event in state.maturities:
        price = unit(event.day) or base
        events.append(
            {
                "id": f"maturity:{event.day.isoformat()}:{event.portfolio_id}:{event.investment_account_id}",
                "type": "maturity",
                "date": event.day,
                "history_date": event.day,
                "observation_date": event.day,
                "quantity": event.gross / price,
                "unit_price": price,
                "amount": event.gross,
                "position_closed": True,
                "unit_factor": ONE,
                "investment_account_id": event.investment_account_id,
                "portfolio_id": event.portfolio_id,
            }
        )
    events.sort(key=lambda e: (str(e["date"]), e.get("trade_id") or 0, e["id"]), reverse=True)
    return {
        "first_purchase_date": first,
        "through": today,
        "points": points,
        "events": events,
        "cash_series": [],
        "summary": {"quantity": None, "cost": state.cost},
        "limitations": [],
        "updated_at": None,
        "sync_status": "ready",
    }
