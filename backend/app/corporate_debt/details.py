"""The details page of a debenture, CRI or CRA: the summary, the purchases, the
history and the payments the CVM report may have missed."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session

from ..core.asset_movements import tidy
from ..core.decimals import financial_precision
from ..core.time_weighted import InstrumentReturns
from ..models import (
    Instrument,
    Movement,
)
from ..schemas import (
    CorporateDebtDetailsResponse,
    CorporateLotResponse,
    CorporatePaymentResponse,
    CorporateSummaryResponse,
    CorporateUnpaidResponse,
    CorporateValueJump,
)
from ..sources.corporate_data import (
    SecuritizedMonth,
)
from . import ledger as ledger_module
from .ledger import (
    BUY,
    SELL,
    CorporateLedger,
    Pricing,
    figures,
    replay,
)
from .services import (
    CENTS,
    SOURCE,
    ZERO,
    CorporateNotFound,
    _scheduled,
    _value_day,
    corporate_position,
    curve_label,
    debenture_of,
    events_of,
    exempt_of,
    kind_of,
    months_of,
    movement_response,
    pricing_of,
    securitized_of,
    terms_of,
    user_movements,
)

ONE = Decimal("1")


# A drop of the value per certificate from one month to the next above this,
# with no payment reported, is flagged as a possible payment.
DROP = Decimal("0.02")


# An unpaid event followed by a generic one within this is a late payment.
LATE_WINDOW = timedelta(days=120)


def possible_payments(months: list[SecuritizedMonth]) -> list[date]:
    """Months whose value per certificate dropped with no payment reported."""
    found = []
    for before, month in zip(months, months[1:], strict=False):
        if (
            before.unit_value
            and month.unit_value
            and month.unit_interest == 0
            and month.unit_amortization == 0
            and month.quantity == before.quantity
            and month.unit_value < before.unit_value * (ONE - DROP)
        ):
            found.append(month.month)
    return found


# A month whose value per certificate moves more than this from the previous
# one is flagged: the report may mix series or carry a typo. The value still
# counts. A quantity that changes alone is not: series are paid in by parts.
JUMP = Decimal("0.2")


def value_jumps(months: list[SecuritizedMonth]) -> list[CorporateValueJump]:
    found = []
    for before, month in zip(months, months[1:], strict=False):
        if not (before.unit_value and month.unit_value):
            continue
        change = month.unit_value / before.unit_value - ONE
        if abs(change) > JUMP:
            found.append(
                CorporateValueJump(
                    month=month.month,
                    before=before.unit_value,
                    after=month.unit_value,
                    quantity_before=before.quantity,
                    quantity_after=month.quantity,
                )
            )
    return found


@financial_precision()
def corporate_details(
    db: Session,
    user_id: int,
    instrument_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    today: date | None = None,
    *,
    returns: InstrumentReturns,
) -> CorporateDebtDetailsResponse:
    today = today or date.today()
    instrument = db.get(Instrument, instrument_id)
    kind = kind_of(instrument)
    if kind is None:
        raise CorporateNotFound("Título não encontrado.")
    movements = user_movements(db, user_id, instrument_id, portfolio_id, investment_account_id)
    trades = [m for m in movements if m.movement_type in (BUY, SELL)]
    if not trades:
        raise CorporateNotFound("Investimento não encontrado neste contexto.")
    first = trades[0].movement_date
    pricing = pricing_of(db, instrument, first, today)
    maturity = securitized_of(instrument).maturity if kind == "securitized" else None
    if pricing.own_curve or kind == "securitized":
        # CRI and CRA change once a month: a point per weekday draws the steps.
        days = [
            first + timedelta(days=offset)
            for offset in range((today - first).days + 1)
            if (first + timedelta(days=offset)).weekday() < 5
        ]
    else:
        days = sorted({d for d in pricing.marks if first <= d <= today} | {m.movement_date for m in trades})
    state = replay(
        movements, _scheduled(instrument), pricing, exempt_of(instrument), today, maturity=maturity, days=days
    )
    exempt = exempt_of(instrument)
    last, _ = _value_day(instrument, pricing, today)
    lots = []
    for lot in state.open_lots():
        unit = pricing.unit_value(lot, today)
        value = lot.quantity * unit
        part = figures(exempt, lot.day, today, value, lot.cost)
        lots.append(
            CorporateLotResponse(
                movement_id=lot.movement.id,
                portfolio_id=lot.movement.portfolio_id,
                investment_account_id=lot.movement.investment_account_id,
                date=lot.day,
                price=lot.movement.unit_price,
                amount=(lot.movement.quantity * lot.movement.unit_price + lot.movement.fees).quantize(CENTS),
                bought_quantity=lot.movement.quantity,
                quantity=lot.quantity,
                cost=lot.cost,
                days=(today - lot.day).days,
                received=lot.received,
                market_value=value,
                gain=part.gain,
                gain_percentage=part.gain / lot.cost if lot.cost else None,
                rate=part.rate,
                rate_bracket=part.bracket,
                tax=part.tax,
                iof=part.iof,
                net_value=part.net,
            )
        )
    value = sum((lot.market_value for lot in lots), ZERO)
    tax = sum((lot.tax for lot in lots), ZERO)
    iof = sum((lot.iof for lot in lots), ZERO)
    unrealized = value - state.cost
    result = state.realized + unrealized
    if kind == "securitized":
        source = "cvm" if last else "purchase"
        price = value / state.quantity if state.quantity else None
    else:
        source = "curve" if last else "purchase"
        price = value / state.quantity if state.quantity else pricing.mark(today)
    gross_return, net_return = returns(db, user_id, instrument_id, portfolio_id, investment_account_id, today)
    summary = CorporateSummaryResponse(
        quantity=state.quantity,
        cost=state.cost,
        price=price,
        price_date=last,
        price_source=source,
        market_value=value,
        issue_value=state.issue_value(pricing, today) if kind == "debenture" else None,
        unrealized=unrealized,
        realized=state.realized,
        result=result,
        result_percentage=gross_return,
        net_result_percentage=net_return,
        tax=tax,
        iof=iof,
        net_value=value - tax - iof,
        income=state.income,
        purchases=state.purchases,
        proceeds=state.proceeds,
        taxes_paid=state.taxes,
    )
    payments = [
        CorporatePaymentResponse(
            kind=p.kind,
            label=p.label,
            date=p.day,
            portfolio_id=p.portfolio_id,
            investment_account_id=p.investment_account_id,
            quantity=p.quantity,
            unit_value=p.unit_value,
            gross=p.gross,
            cost=p.cost,
            tax=p.tax,
            net=p.net,
            source=p.source,
            movement_id=p.movement_id,
        )
        for p in sorted(state.payments, key=lambda p: p.day, reverse=True)
    ]
    limitations = []
    # A payment the issuer missed and paid later: the SND records the late
    # payment as an "evento genérico" a few weeks after (AALR13: juros and
    # amortização of 06/04/2026 unpaid, R$ 212,27 on 07/05/2026).
    late = (
        [event for event in events_of(instrument) if event.kind == "other" and event.settled]
        if kind == "debenture"
        else []
    )
    unpaid = []
    for item in state.unpaid:
        paid = next((event for event in late if item.day < event.day <= item.day + LATE_WINDOW), None)
        if paid is not None:
            limitations.append(
                f"{item.label} de {item.day:%d/%m/%Y} não foi pago no dia; o pagamento de "
                f"{paid.day:%d/%m/%Y} conta como o pagamento em atraso."
            )
            continue
        unpaid.append(
            CorporateUnpaidResponse(
                label=item.label,
                date=item.day,
                portfolio_id=item.portfolio_id,
                investment_account_id=item.investment_account_id,
                quantity=item.quantity,
                unit_value=item.unit_value,
            )
        )
    if kind == "debenture":
        entry = debenture_of(instrument)
        description = dict(
            product="DEB",
            code=entry.code,
            name=entry.name,
            issuer=entry.issuer,
            issuer_cnpj=entry.cnpj,
            isin=entry.isin,
            maturity=entry.maturity,
            rate_label=entry.rate_label,
            situation=entry.situation,
        )
        flagged: list[date] = []
        jumps = []
        if not pricing.marks:
            limitations.append("Os preços desta debênture ainda não foram importados.")
    else:
        entry = securitized_of(instrument)
        terms = terms_of(instrument)
        description = dict(
            product=entry.kind,
            code=entry.code,
            name=entry.name,
            issuer=entry.issuer,
            issuer_cnpj=entry.issuer_cnpj,
            isin=entry.isin,
            maturity=entry.maturity,
            rate_label=curve_label(terms) if terms else entry.rate_text,
            rate_text=entry.rate_text,
            indexer=terms[0] if terms else None,
            rate=terms[1] if terms else None,
            situation=entry.situation,
        )
        months = months_of(instrument)
        flagged = [month for month in possible_payments(months) if month >= first.replace(day=1)]
        jumps = [jump for jump in value_jumps(months) if jump.month >= first.replace(day=1)]
        if last is None or last < first:
            limitations.append(
                "Ainda sem valor depois da compra: o certificado vale o preço pago até o próximo valor mensal."
            )
    if state.clamped:
        limitations.append(
            "Há venda maior que os títulos em carteira, ou operação depois do resgate; ela foi limitada ao que havia."
        )
    return tidy(
        CorporateDebtDetailsResponse(
            instrument_id=instrument_id,
            kind=kind,
            exempt=exempt,
            **description,
            position=corporate_position(db, instrument, movements, today),
            movements=[movement_response(m, instrument) for m in reversed(movements)],
            payments=payments,
            unpaid=unpaid,
            possible_payments=flagged,
            value_jumps=jumps,
            lots=lots,
            summary=summary,
            closed_on=state.closed_on,
            history=_history(trades, state, pricing, days, today, first),
            portfolio_id=portfolio_id,
            investment_account_id=investment_account_id,
            limitations=limitations,
        )
    )


def _history(
    trades: list[Movement], state: CorporateLedger, pricing: Pricing, days: list[date], today: date, first: date
) -> dict:
    """Points and events in the shape of an investment's history (charts)."""
    points = []
    for day in days:
        snapshot = state.snapshots.get(day)
        if snapshot is None:
            continue
        price = snapshot.value / snapshot.quantity if snapshot.quantity else pricing.mark(day)
        points.append(
            {
                "date": day,
                "price": price,
                "historical_close": price,
                "source_close": price,
                "source": SOURCE,
                "adjustment_basis": "unadjusted",
                "basis_date": None,
                "quantity": snapshot.quantity,
                "cost": snapshot.cost,
                "market_value": snapshot.value,
                "unit_factor": ONE,
                "adjustment_event_ids": [],
                "intraday": False,
                "gap": price is None,
            }
        )
    events = []
    for movement in trades:
        kind = "buy" if movement.movement_type == BUY else "sell"
        events.append(
            {
                "id": f"movement:{movement.id}",
                "trade_id": movement.id,
                "type": kind,
                "date": movement.movement_date,
                "history_date": movement.movement_date,
                "observation_date": movement.movement_date,
                "quantity": movement.quantity,
                "unit_price": movement.unit_price,
                "fees": movement.fees,
                "unit_factor": ONE,
                "adjustment_action_ids": [],
                "adjusted_quantity": movement.quantity,
                "adjusted_unit_price": movement.unit_price,
                "position_closed": False,
                "day_trade": False,
                "amount": (movement.quantity * movement.unit_price).quantize(CENTS),
                "investment_account_id": movement.investment_account_id,
                "portfolio_id": movement.portfolio_id,
            }
        )
    cumulative, cash = ZERO, []
    for payment in sorted(state.payments, key=lambda p: p.day):
        closing = payment.kind in ledger_module.CLOSING_KINDS
        events.append(
            {
                "id": (
                    f"{payment.kind}:{payment.day.isoformat()}:{payment.portfolio_id}:{payment.investment_account_id}"
                ),
                "type": "maturity" if closing else "coupon",
                "date": payment.day,
                "history_date": payment.day,
                "observation_date": payment.day,
                "quantity": payment.quantity,
                "unit_price": payment.unit_value,
                "amount": payment.gross,
                "position_closed": closing,
                "unit_factor": ONE,
                "investment_account_id": payment.investment_account_id,
                "portfolio_id": payment.portfolio_id,
            }
        )
        if not closing:
            cumulative += payment.gross
            cash.append({"date": payment.day, "amount": payment.gross, "cumulative_distributions": cumulative})
    events.sort(key=lambda e: (str(e["date"]), e.get("trade_id") or 0, e["id"]), reverse=True)
    return {
        "first_purchase_date": first,
        "through": today,
        "points": points,
        "events": events,
        "cash_series": cash,
        "summary": {"quantity": state.quantity, "cost": state.cost},
        "limitations": [],
        "updated_at": None,
        "sync_status": "ready",
    }
