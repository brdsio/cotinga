"""When each investment turns into money, if sold or redeemed today.

Gross values, as in the investments list (the income tax withheld or paid by
DARF is not taken out). Rules:

- B3 (stocks, FII, ETF, BDR): the sale settles in D+2, B3 sessions.
- Tesouro Direto: a sale asked by 13h settles the same day, later the next
  business day; the report counts D+1. Educa+ and Renda+ can't be sold in
  the 60 days after each purchase (each lot on its own).
- Funds and pension plans: the payment term, counted from the request, the
  investor's when typed, else CVM's; without either, the fund is flagged. A
  closed fund takes no redemption: the day it is expected to end, or none.
- Bank titles: the same day with daily liquidity, else at maturity.
- Debentures, CRI and CRA: at maturity.

A request made on a weekend or holiday counts from the next business day.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session

from ..bank_securities.services import terms_of
from ..core.decimals import financial_precision
from ..corporate_debt.services import debenture_of, kind_of, securitized_of
from ..funds.services import redemption_terms_of
from ..government_bonds.services import BONDS, bond_ledger, entry_of
from ..investments.positions import positions_for_user
from ..market.calendar import B3, NATIONAL, ExchangeCalendar
from ..models import Instrument
from ..schemas import (
    LiquidityBucket,
    LiquidityBucketResponse,
    LiquidityItemResponse,
    LiquidityResponse,
    PositionResponse,
)

ZERO = Decimal("0")
LISTED_SETTLEMENT = 2
BOND_SETTLEMENT = 1
LOCKUP = timedelta(days=60)
BUCKETS: tuple[LiquidityBucket, ...] = ("d1", "d5", "m1", "m3", "m6", "y1", "y5", "later", "closed", "unknown")


def first_session(calendar: ExchangeCalendar, day: date) -> date:
    """The day a request made on ``day`` counts from."""
    return day if calendar.is_session(day) else calendar.next_session(day)


def add_sessions(calendar: ExchangeCalendar, day: date, count: int) -> date:
    for _ in range(count):
        day = calendar.next_session(day)
    return day


def bucket_of(available_on: date | None, today: date, closed: bool = False) -> LiquidityBucket:
    if available_on is None:
        return "closed" if closed else "unknown"
    start = first_session(NATIONAL, today)
    if available_on <= add_sessions(NATIONAL, start, 1):
        return "d1"
    if available_on <= add_sessions(NATIONAL, start, 5):
        return "d5"
    for key, days in (("m1", 30), ("m3", 90), ("m6", 180)):
        if available_on <= today + timedelta(days=days):
            return key
    for key, years in (("y1", 1), ("y5", 5)):
        if available_on <= years_after(today, years):
            return key
    return "later"


def years_after(day: date, years: int) -> date:
    """The same day ``years`` later; 29/02 becomes 28/02 out of a leap year."""
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28)


def value_of(position: PositionResponse) -> Decimal:
    """The value both reports show: the price of the moment on B3, else the
    last close or the curve."""
    if position.asset_class == "equity" and position.current_market_value is not None:
        return position.current_market_value
    return position.market_value or ZERO


def _item(position: PositionResponse, value: Decimal, today: date, **fields) -> LiquidityItemResponse:
    return LiquidityItemResponse(
        instrument_id=position.instrument_id,
        # As the investments list names it.
        name=position.ticker,
        asset_class=position.asset_class,
        product=position.product,
        value=value,
        bucket=bucket_of(fields.get("available_on"), today, closed=fields["rule"] == "closed"),
        **fields,
    )


def _at_maturity(position: PositionResponse, maturity: date | None, today: date) -> LiquidityItemResponse:
    if maturity is None:
        return _item(position, value_of(position), today, rule="unknown")
    return _item(position, value_of(position), today, rule="maturity", available_on=first_session(NATIONAL, maturity))


def _fund(db: Session, user_id: int, position: PositionResponse, today: date) -> LiquidityItemResponse:
    instrument = db.get(Instrument, position.instrument_id)
    terms, _ = redemption_terms_of(db, user_id, instrument)
    if terms is None:
        return _item(position, value_of(position), today, rule="missing_terms")
    if terms.closed:
        # An expected end already gone by says nothing about when it pays.
        ends = terms.closes_on if terms.closes_on and terms.closes_on > today else None
        return _item(
            position,
            value_of(position),
            today,
            rule="closed",
            closes_on=terms.closes_on,
            terms_source=terms.source,
            available_on=first_session(NATIONAL, ends) if ends else None,
        )
    start = first_session(NATIONAL, today)
    if terms.business_days:
        paid = add_sessions(NATIONAL, start, terms.payment_days)
    else:
        paid = first_session(NATIONAL, start + timedelta(days=terms.payment_days))
    return _item(
        position,
        value_of(position),
        today,
        rule="settlement",
        days=terms.payment_days,
        conversion_days=terms.conversion_days,
        business_days=terms.business_days,
        terms_source=terms.source,
        available_on=paid,
    )


def _bond(db: Session, position: PositionResponse, movements: list, today: date) -> list[LiquidityItemResponse]:
    """D+1; the Educa+ and Renda+ lots still in their lockup apart, by the
    day each one is free."""
    instrument = db.get(Instrument, position.instrument_id)
    sale = add_sessions(B3, first_session(B3, today), BOND_SETTLEMENT)
    value = value_of(position)
    if not entry_of(instrument).family.installments or not movements:
        return [_item(position, value, today, rule="settlement", days=BOND_SETTLEMENT, available_on=sale)]
    lots = bond_ledger(db, instrument, movements, today).open_lots()
    quantity = sum((lot.quantity for lot in lots), ZERO)
    locked: dict[date, Decimal] = {}
    for lot in lots:
        if lot.day + LOCKUP > today:
            locked[lot.day + LOCKUP] = locked.get(lot.day + LOCKUP, ZERO) + lot.quantity
    items = []
    free = quantity - sum(locked.values(), ZERO)
    if free > 0:
        share = value * free / quantity
        items.append(_item(position, share, today, rule="settlement", days=BOND_SETTLEMENT, available_on=sale))
    for unlocks_on, units in sorted(locked.items()):
        paid = add_sessions(B3, first_session(B3, unlocks_on), BOND_SETTLEMENT)
        share = value * units / quantity if quantity else ZERO
        items.append(_item(position, share, today, rule="lockup", unlocks_on=unlocks_on, available_on=paid))
    return items


@financial_precision()
def liquidity_report(
    db: Session, user_id: int, portfolio_id: int | None, today: date | None = None
) -> LiquidityResponse:
    today = today or date.today()
    positions = positions_for_user(db, user_id, portfolio_id)
    bonds = BONDS.instruments(db, user_id, portfolio_id)
    items: list[LiquidityItemResponse] = []
    for position in positions:
        # A short sale is a debt, not money to come.
        if position.quantity <= 0 or value_of(position) <= 0:
            continue
        if position.asset_class == "equity":
            paid = add_sessions(B3, first_session(B3, today), LISTED_SETTLEMENT)
            items.append(
                _item(position, value_of(position), today, rule="settlement", days=LISTED_SETTLEMENT, available_on=paid)
            )
        elif position.asset_class == "fund":
            items.append(_fund(db, user_id, position, today))
        elif position.asset_class == "government_bond":
            items += _bond(db, position, bonds.get(position.instrument_id, []), today)
        elif position.asset_class == "private_credit":
            terms = terms_of(db.get(Instrument, position.instrument_id))
            if terms.daily_liquidity:
                items.append(
                    _item(
                        position,
                        value_of(position),
                        today,
                        rule="daily",
                        days=0,
                        available_on=first_session(NATIONAL, today),
                    )
                )
            else:
                items.append(_at_maturity(position, terms.maturity, today))
        else:
            instrument = db.get(Instrument, position.instrument_id)
            if kind_of(instrument) == "debenture":
                maturity = debenture_of(instrument).maturity
            else:
                maturity = securitized_of(instrument).maturity
            items.append(_at_maturity(position, maturity, today))

    items.sort(key=lambda item: (item.available_on is None, item.available_on or today, -item.value, item.name))
    totals = dict.fromkeys(BUCKETS, ZERO)
    for item in items:
        totals[item.bucket] += item.value
    return LiquidityResponse(
        portfolio_id=portfolio_id,
        as_of=today,
        total=sum((item.value for item in items), ZERO),
        buckets=[LiquidityBucketResponse(key=key, value=value) for key, value in totals.items()],
        items=items,
    )
