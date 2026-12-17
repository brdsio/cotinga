"""The details page of a Tesouro Direto bond: the summary, the purchases still
held, the history, the coupons and the installments."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session, select

from ..core.asset_movements import tidy
from ..core.decimals import financial_precision
from ..core.time_weighted import InstrumentReturns
from ..models import (
    Instrument,
    MarketDataSync,
    Movement,
)
from ..schemas import (
    BondEventResponse,
    BondLotResponse,
    BondMissingPayment,
    BondSummaryResponse,
    GovernmentBondDetailsResponse,
)
from . import ledger as ledger_module
from .ledger import PURCHASE, SALE, BondLedger, figures, replay
from .services import (
    CENTS,
    SOURCE,
    ZERO,
    BondNotFound,
    bond_position,
    entry_of,
    is_bond,
    movement_response,
    payments_of,
    prices_of,
    taxable_shares,
    user_movements,
)


@financial_precision()
def bond_details(
    db: Session,
    user_id: int,
    instrument_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    today: date | None = None,
    *,
    returns: InstrumentReturns,
) -> GovernmentBondDetailsResponse:
    today = today or date.today()
    instrument = db.get(Instrument, instrument_id)
    if not is_bond(instrument):
        raise BondNotFound("Título não encontrado.")
    movements = user_movements(db, user_id, instrument_id, portfolio_id, investment_account_id)
    trades = [m for m in movements if m.movement_type in (PURCHASE, SALE)]
    if not trades:
        raise BondNotFound("Investimento não encontrado neste contexto.")
    entry = entry_of(instrument)
    prices = prices_of(db, instrument_id, today)
    first = trades[0].movement_date
    price_days = sorted(prices)
    days = sorted({d for d in price_days if d >= first} | {m.movement_date for m in trades})
    shares = taxable_shares(db, user_id, today) if entry.family.code == "LFT" else None
    state = replay(
        movements,
        prices,
        payments_of(instrument),
        entry,
        today,
        days=days,
        published_through=entry.last_day,
        taxable_share=shares,
    )
    price_date = price_days[-1] if price_days else None
    price = prices[price_date] if price_date else None
    lots = []
    for lot in state.open_lots():
        part = figures(lot, lot.quantity, lot.cost, price, today, entry) if price is not None else None
        amount = (lot.movement.quantity * lot.price + lot.movement.fees).quantize(CENTS)
        gain = part.gross - lot.cost if part else None
        lots.append(
            BondLotResponse(
                movement_id=lot.movement.id,
                portfolio_id=lot.movement.portfolio_id,
                investment_account_id=lot.movement.investment_account_id,
                date=lot.day,
                price=lot.price,
                amount=amount,
                bought_quantity=lot.movement.quantity,
                quantity=lot.quantity,
                cost=lot.cost,
                days=(today - lot.day).days,
                received=lot.received,
                market_value=part.gross if part else None,
                gain=gain,
                gain_percentage=gain / lot.cost if gain is not None and lot.cost else None,
                rate=part.rate if part else None,
                rate_bracket=part.bracket if part else None,
                tax=part.tax if part else None,
                iof=part.iof if part else None,
                custody=part.custody if part else None,
                net_value=part.net if part else None,
            )
        )
    value = state.quantity * price if price is not None else None
    unrealized = value - state.cost if value is not None else None
    result = (
        state.realized + unrealized if unrealized is not None else (state.realized if state.quantity == 0 else None)
    )

    def estimate(pick):
        return sum((pick(lot) for lot in lots), ZERO) if price is not None else None

    tax, iof, custody = estimate(lambda lot: lot.tax), estimate(lambda lot: lot.iof), estimate(lambda lot: lot.custody)
    gross_return, net_return = returns(db, user_id, instrument_id, portfolio_id, investment_account_id, today)
    summary = BondSummaryResponse(
        quantity=state.quantity,
        cost=state.cost,
        price=price,
        price_date=price_date,
        market_value=value,
        unrealized=unrealized,
        realized=state.realized,
        result=result,
        result_percentage=gross_return if result is not None else None,
        net_result_percentage=net_return if result is not None else None,
        tax=tax,
        iof=iof,
        custody=custody,
        net_value=value - tax - iof - custody if value is not None else None,
        income=state.income,
        purchases=state.purchases,
        proceeds=state.proceeds,
        taxes_paid=state.taxes,
        custody_paid=state.custody_paid,
    )
    events = [
        BondEventResponse(
            kind=e.kind,
            date=e.day,
            portfolio_id=e.portfolio_id,
            investment_account_id=e.investment_account_id,
            quantity=e.quantity,
            unit_value=e.unit_value,
            gross=e.gross,
            cost=e.cost,
            tax=e.tax,
            custody=e.custody,
            net=e.net,
            source=e.source,
            movement_id=e.movement_id,
        )
        for e in sorted(state.events, key=lambda e: e.day, reverse=True)
    ]
    limitations = []
    if not prices:
        limitations.append("Os preços do Tesouro ainda não foram importados para este título.")
    if state.clamped:
        limitations.append(
            "Há venda maior que os títulos em carteira, ou operação depois do vencimento; "
            "ela foi limitada ao que havia."
        )
    maturity = next((e for e in state.events if e.kind == "maturity" and e.source == "estimated"), None)
    if maturity is not None:
        limitations.append(
            f"O Tesouro ainda não publicou o valor pago no vencimento de {maturity.day:%d/%m/%Y}: "
            "estimado pelo último preço."
        )
    position = bond_position(db, instrument, movements, today, shares=shares)
    latest = entry.last_day
    return tidy(
        GovernmentBondDetailsResponse(
            instrument_id=instrument_id,
            code=instrument.ticker,
            name=entry.name,
            bond_type=entry.bond_type,
            maturity=entry.maturity,
            indexer=entry.family.indexer,
            coupons=entry.family.coupons,
            installments=bool(entry.family.installments),
            active=latest is not None and latest >= today - timedelta(days=10),
            first_day=entry.first_day,
            last_day=entry.last_day,
            position=position,
            movements=[movement_response(m, instrument) for m in reversed(movements)],
            events=events,
            lots=lots,
            summary=summary,
            missing=[
                BondMissingPayment(
                    kind=item.kind,
                    date=item.day,
                    portfolio_id=item.portfolio_id,
                    investment_account_id=item.investment_account_id,
                    quantity=item.quantity,
                )
                for item in state.missing
            ],
            matured_on=state.matured_on,
            history=_history(db, instrument_id, trades, prices, state, days, today, first),
            portfolio_id=portfolio_id,
            investment_account_id=investment_account_id,
            limitations=limitations,
        )
    )


def _history(
    db: Session,
    instrument_id: int,
    trades: list[Movement],
    prices: dict[date, Decimal],
    state: BondLedger,
    days: list[date],
    today: date,
    first: date,
) -> dict:
    """Points and events in the shape of an investment's history (charts):
    trades and the Treasury's payments; the custody charges stay in the
    detail's history only."""
    points = []
    previous = None
    for day in days:
        snapshot = state.snapshots.get(day)
        price = prices.get(day)
        if previous and (day - previous).days > 7:
            points.append(
                {
                    "date": previous + timedelta(days=1),
                    "price": None,
                    "historical_close": None,
                    "source_close": None,
                    "quantity": None,
                    "cost": None,
                    "market_value": None,
                    "unit_factor": None,
                    "intraday": False,
                    "gap": True,
                }
            )
        points.append(
            {
                "date": day,
                "price": price,
                "historical_close": price,
                "source_close": price,
                "source": SOURCE if price is not None else None,
                "adjustment_basis": "unadjusted",
                "basis_date": None,
                "quantity": snapshot.quantity if snapshot else None,
                "cost": snapshot.cost if snapshot else None,
                "market_value": snapshot.quantity * price
                if snapshot and price is not None
                else (ZERO if snapshot and snapshot.quantity == 0 else None),
                "unit_factor": Decimal("1"),
                "adjustment_event_ids": [],
                "intraday": False,
                "gap": price is None,
            }
        )
        previous = day
    price_days = sorted(prices)

    def observed(day: date) -> date | None:
        found = next((d for d in price_days if d >= day), None)
        return found if found and (found - day).days <= 7 else None

    closing = set()
    for sale in state.sales:
        day = sale.movement.movement_date
        snapshot = state.snapshots.get(day)
        same_day = [m for m in trades if m.movement_date == day]
        if (
            snapshot is not None
            and snapshot.quantity <= ledger_module.TOLERANCE
            and same_day[-1].id == sale.movement.id
        ):
            closing.add(sale.movement.id)
    events = []
    for movement in trades:
        kind = "buy" if movement.movement_type == PURCHASE else "sell"
        events.append(
            {
                "id": f"movement:{movement.id}",
                "trade_id": movement.id,
                "type": kind,
                "date": movement.movement_date,
                "history_date": movement.movement_date,
                "observation_date": observed(movement.movement_date),
                "quantity": movement.quantity,
                "unit_price": movement.unit_price,
                "fees": movement.fees,
                "unit_factor": Decimal("1"),
                "adjustment_action_ids": [],
                "adjusted_quantity": movement.quantity,
                "adjusted_unit_price": movement.unit_price,
                "position_closed": movement.id in closing,
                "day_trade": False,
                "amount": (movement.quantity * movement.unit_price).quantize(CENTS),
                "investment_account_id": movement.investment_account_id,
                "portfolio_id": movement.portfolio_id,
            }
        )
    cumulative, cash = ZERO, []
    for event in sorted(state.events, key=lambda e: e.day):
        if event.kind == "custody":
            continue
        events.append(
            {
                "id": f"{event.kind}:{event.day.isoformat()}:{event.portfolio_id}:{event.investment_account_id}",
                "type": event.kind,
                "date": event.day,
                "history_date": event.day,
                "observation_date": observed(event.day),
                "quantity": event.quantity,
                "unit_price": event.unit_value,
                "amount": event.gross,
                "position_closed": event.kind == "maturity",
                "unit_factor": Decimal("1"),
                "investment_account_id": event.investment_account_id,
                "portfolio_id": event.portfolio_id,
            }
        )
        if event.kind in ("coupon", "installment"):
            cumulative += event.gross
            cash.append({"date": event.day, "amount": event.gross, "cumulative_distributions": cumulative})
    events.sort(key=lambda e: (str(e["date"]), e.get("trade_id") or 0, e["id"]), reverse=True)
    sync = db.exec(select(MarketDataSync).where(MarketDataSync.instrument_id == instrument_id)).one_or_none()
    return {
        "first_purchase_date": first,
        "through": today,
        "points": points,
        "events": events,
        "cash_series": cash,
        "summary": {"quantity": state.quantity, "cost": state.cost},
        "limitations": [],
        "updated_at": sync.last_success_at if sync else None,
        "sync_status": sync.status if sync else "pending",
    }
