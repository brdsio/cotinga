"""The details page of a fund or pension plan: the summary, the applications
still held, the history and the come-cotas."""

from __future__ import annotations

from collections import defaultdict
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
    FundComeCotasResponse,
    FundDetailsResponse,
    FundLotResponse,
    FundSummaryResponse,
)
from ..sources.cvm_funds import (
    format_cnpj,
)
from . import ledger as ledger_module
from .ledger import FundLedger, amount_of, estimate, regime_label, replay
from .services import (
    SOURCE,
    ZERO,
    FundNotFound,
    _latest,
    entry_of,
    fund_position,
    is_fund,
    movement_response,
    product_of,
    quotes_of,
    redemption_terms_of,
    regime_of,
    registry_regime,
    user_movements,
)


def _lot_response(lot, quota: Decimal | None, today: date, product: str) -> FundLotResponse:
    figures = estimate(lot, lot.quantity, lot.cost, quota, today, product) if quota is not None else None
    # Before income tax: the come-cotas these quotas paid counts back.
    gain = figures.gain + lot.withheld if figures else None
    return FundLotResponse(
        movement_id=lot.movement.id,
        portfolio_id=lot.movement.portfolio_id,
        investment_account_id=lot.movement.investment_account_id,
        date=lot.day,
        quota=lot.quota,
        amount=lot.amount,
        applied_quantity=lot.applied_quantity,
        quantity=lot.quantity,
        cost=lot.cost,
        days=(today - lot.day).days,
        tax_regime=lot.regime,
        tax_regime_label=regime_label(lot.regime) or lot.regime,
        pension_plan=lot.plan,
        market_value=figures.gross if figures else None,
        gain=gain,
        gain_percentage=gain / lot.cost if gain is not None and lot.cost else None,
        rate=figures.rate if figures else None,
        rate_bracket=figures.bracket if figures else None,
        tax=figures.tax if figures else None,
        iof=figures.iof if figures else None,
        net_value=figures.net if figures else None,
        come_cotas_amount=lot.withheld,
        come_cotas_quantity=lot.cancelled,
        come_cotas=[
            FundComeCotasResponse(
                date=item.day, quota=item.quota, rate=item.rate, quantity=item.quantity, amount=item.amount
            )
            for item in lot.come_cotas
        ],
    )


@financial_precision()
def fund_details(
    db: Session,
    user_id: int,
    instrument_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    today: date | None = None,
    *,
    returns: InstrumentReturns,
) -> FundDetailsResponse:
    today = today or date.today()
    instrument = db.get(Instrument, instrument_id)
    if not is_fund(instrument):
        raise FundNotFound("Fundo não encontrado.")
    movements = user_movements(db, user_id, instrument_id, portfolio_id, investment_account_id)
    if not movements:
        raise FundNotFound("Investimento não encontrado neste contexto.")
    entry = entry_of(instrument)
    product = product_of(instrument)
    quotes = quotes_of(db, instrument_id, today)
    first = movements[0].movement_date
    quote_days = sorted(day for day in quotes if day >= first)
    days = sorted(set(quote_days) | {m.movement_date for m in movements})
    regime = regime_of(db, user_id, instrument)
    state = replay(movements, quotes, today, product=product, come_cotas=entry.come_cotas, days=days, regime=regime)
    quote_date, quota, _ = _latest(quotes, today)
    lots = [_lot_response(lot, quota, today, product) for lot in state.open_lots()]
    value = state.quantity * quota if quota is not None else None
    unrealized = value - state.cost + state.withheld if value is not None else None
    tax = sum((lot.tax for lot in lots if lot.tax is not None), ZERO) if quota is not None else None
    iof = sum((lot.iof for lot in lots if lot.iof is not None), ZERO) if quota is not None else None
    result = state.realized + unrealized if unrealized is not None else None
    gross_return, net_return = returns(db, user_id, instrument_id, portfolio_id, investment_account_id, today)
    summary = FundSummaryResponse(
        quantity=state.quantity,
        cost=state.cost,
        quota=quota,
        quote_date=quote_date,
        market_value=value,
        unrealized=unrealized,
        realized=state.realized,
        result=result,
        result_percentage=gross_return if result is not None else None,
        net_result_percentage=net_return if result is not None else None,
        tax=tax,
        iof=iof,
        net_value=value - tax - iof if value is not None and tax is not None and iof is not None else None,
        come_cotas_amount=state.come_cotas_paid,
        purchases=state.purchases,
        sales=state.sales,
    )
    limitations = []
    if not quotes:
        limitations.append("As cotas da CVM ainda não foram importadas para este fundo.")
    if state.clamped:
        limitations.append(
            "Há resgate maior que as cotas que restaram depois do come-cotas. Ele foi contado como resgate total, pelo "
            "valor salvo, e o come-cotas das cotas a mais, como não cobrado."
        )
    if state.pending_come_cotas:
        months = ", ".join(f"{day:%m/%Y}" for day in state.pending_come_cotas)
        limitations.append(f"Come-cotas de {months} aguarda a última cota do mês na CVM.")
    sync = db.exec(select(MarketDataSync).where(MarketDataSync.instrument_id == instrument_id)).one_or_none()
    history = _history(movements, quotes, state, days, today, product, first, sync, regime)
    position = fund_position(db, instrument, movements, today)
    terms, cvm_terms = redemption_terms_of(db, user_id, instrument)
    return tidy(
        FundDetailsResponse(
            instrument_id=instrument_id,
            key=instrument.ticker,
            cnpj=format_cnpj(entry.cnpj),
            subclass=entry.subclass,
            name=entry.short_name,
            full_name=entry.name,
            fund_name=entry.fund_name,
            product=product,
            classification=entry.classification,
            anbima_classification=entry.anbima_classification,
            status=entry.status,
            fund_type=entry.fund_type,
            come_cotas=product == "fund"
            and (
                bool(state.come_cotas)
                or entry.come_cotas
                and any(lot.regime in ledger_module.COME_COTAS for lots in state.lots.values() for lot in lots)
            ),
            position=position,
            movements=[movement_response(m, instrument, regime) for m in reversed(movements)],
            lots=lots,
            summary=summary,
            history=history,
            portfolio_id=portfolio_id,
            investment_account_id=investment_account_id,
            limitations=limitations,
            redemption_terms=terms,
            cvm_redemption_terms=cvm_terms,
            tax_regime=regime,
            registry_tax_regime=registry_regime(instrument),
        )
    )


def _history(
    movements, quotes, state: FundLedger, days, today, product, first, sync, regime: str | None = None
) -> dict:
    """Points and events in the shape of an investment's history (charts)."""
    points = []
    previous = None
    for day in days:
        snapshot = state.snapshots.get(day)
        quota = quotes.get(day)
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
                "price": quota,
                "historical_close": quota,
                "source_close": quota,
                "source": SOURCE if quota is not None else None,
                "adjustment_basis": "unadjusted",
                "basis_date": None,
                "quantity": snapshot.quantity if snapshot else None,
                "cost": snapshot.cost if snapshot else None,
                "market_value": snapshot.quantity * quota
                if snapshot and quota is not None
                else (ZERO if snapshot and snapshot.quantity == 0 else None),
                "unit_factor": Decimal("1"),
                "adjustment_event_ids": [],
                "intraday": False,
                "gap": quota is None,
            }
        )
        previous = day
    quote_days = sorted(quotes)
    closed_ids = _closing_movements(movements, state)
    events = []
    for movement in movements:
        observation = next((day for day in quote_days if day >= movement.movement_date), None)
        kind = movement.movement_type
        if kind == "subscription" and product == "pension":
            kind = "contribution"
        amount = amount_of(movement)
        events.append(
            {
                "id": f"movement:{movement.id}",
                "trade_id": movement.id,
                "type": kind,
                "date": movement.movement_date,
                "history_date": movement.movement_date,
                "observation_date": observation
                if observation and (observation - movement.movement_date).days <= 7
                else None,
                "quantity": movement.quantity,
                "unit_price": movement.unit_price,
                "fees": ZERO,
                "unit_factor": Decimal("1"),
                "adjustment_action_ids": [],
                "adjusted_quantity": movement.quantity,
                "adjusted_unit_price": movement.unit_price,
                "position_closed": movement.id in closed_ids,
                "day_trade": False,
                "amount": amount,
                "withholding": movement.withholding_tax,
                "iof": movement.iof,
                "tax_regime": (regime or movement.tax_regime) if movement.movement_type == "subscription" else None,
                "pension_plan": movement.pension_plan,
                "investment_account_id": movement.investment_account_id,
                "portfolio_id": movement.portfolio_id,
            }
        )
    by_day: dict[tuple[date, int], list] = defaultdict(list)
    for lot, event in state.come_cotas:
        by_day[(event.day, lot.movement.investment_account_id)].append((lot, event))
    for (day, account), items in by_day.items():
        quantity = sum((event.quantity for _, event in items), ZERO)
        amount = sum((event.amount for _, event in items), ZERO)
        rates = {event.rate for _, event in items}
        events.append(
            {
                "id": f"come_cotas:{day.isoformat()}:{account}",
                "type": "come_cotas",
                "date": day,
                "history_date": day,
                "observation_date": day,
                "quantity": quantity,
                "unit_price": items[0][1].quota,
                "amount": amount,
                "rate": rates.pop() if len(rates) == 1 else None,
                "investment_account_id": account,
                "portfolio_id": items[0][0].movement.portfolio_id,
                "unit_factor": Decimal("1"),
            }
        )
    events.sort(key=lambda e: (str(e["date"]), e.get("trade_id") or 0, e["id"]), reverse=True)
    return {
        "first_purchase_date": first,
        "through": today,
        "points": points,
        "events": events,
        "cash_series": [],
        "summary": {"quantity": state.quantity, "cost": state.cost},
        "limitations": [],
        "updated_at": sync.last_success_at if sync else None,
        "sync_status": sync.status if sync else "pending",
    }


def _closing_movements(movements: list[Movement], state: FundLedger) -> set[int]:
    """Redemptions that left nothing in the scope."""
    closed = set()
    for redemption in state.redemptions:
        day = redemption.movement.movement_date
        later = [m for m in movements if m.movement_date <= day]
        snapshot = state.snapshots.get(day)
        if (
            snapshot is not None
            and snapshot.quantity <= ledger_module.TOLERANCE
            and later[-1].id == redemption.movement.id
        ):
            closed.add(redemption.movement.id)
    return closed
