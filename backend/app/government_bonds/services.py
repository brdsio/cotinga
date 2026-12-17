"""Tesouro Direto: the catalog entry, movements and positions. The details
page is in ``details`` and the price sync in ``sync``.

An instrument of market ``TESOURO`` is a bond of the Treasury: its code is
the Treasury's code of the type and the maturity (``NTNB-20350515``). The
catalog's entry and the payments (coupons, installments, maturity) are
copied to the instrument when a movement is registered and on each sync, so
positions never depend on the Treasury's files being downloaded. The sell
price of each day goes to ``daily_prices``; the buy price and the rates
ride along in ``raw_data``.
"""

from __future__ import annotations

import json
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal, localcontext

from sqlmodel import Session, select

from ..core.asset_movements import AssetClass, metadata_of, sync_state, tidy, upsert_instrument
from ..core.decimals import financial_precision
from ..models import (
    BOND_MARKET,
    BOND_MOVEMENTS,
    DailyPrice,
    Instrument,
    Movement,
    utc_now,
)
from ..schemas import (
    BondAvailableResponse,
    BondHolding,
    BondMovementInput,
    BondMovementResponse,
    BondQuoteResponse,
    BondSearchItem,
    ClosedPositionResponse,
    CreateBondMovementRequest,
    PositionResponse,
)
from ..sources.tesouro_direto import BondEntry, Payments, TesouroData, normalize, parse_code
from . import ledger as ledger_module
from .ledger import COUPON, PURCHASE, SALE, BondLedger, BondLedgerError, replay, sale_estimate

ZERO = Decimal("0")
SOURCE = "tesouro_transparente"
CENTS = Decimal("0.01")
QUANTITY_PLACES = Decimal("1e-8")
LOOKBACK = timedelta(days=10)
TYPES = {"purchase": PURCHASE, "sale": SALE, "coupon": COUPON}
NAMES = {value: key for key, value in TYPES.items()}


class BondNotFound(LookupError):
    pass


class BondConflict(Exception):
    pass


def is_bond(instrument: Instrument | None) -> bool:
    return instrument is not None and instrument.market == BOND_MARKET


def entry_of(instrument: Instrument) -> BondEntry:
    data = metadata_of(instrument)
    if not data.get("bond_type"):
        raise BondNotFound("Título sem cadastro do Tesouro.")
    return BondEntry.from_metadata(data)


def payments_of(instrument: Instrument) -> Payments:
    return Payments.from_metadata(metadata_of(instrument).get("payments"))


def _apply_entry(instrument: Instrument, entry: BondEntry, payments: Payments | None = None) -> None:
    instrument.asset_class = "government_bond"
    instrument.instrument_type = entry.family.code
    instrument.classification_source = "tesouro"
    instrument.classification_updated_at = utc_now()
    instrument.name = entry.name
    kept = metadata_of(instrument).get("payments")
    metadata = entry.as_metadata() | {"payments": payments.as_metadata() if payments is not None else kept}
    instrument.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)


def bond_instrument(db: Session, entry: BondEntry, payments: Payments | None = None) -> Instrument:
    instrument = upsert_instrument(db, BOND_MARKET, entry.code, "government_bond")
    _apply_entry(instrument, entry, payments)
    db.add(instrument)
    return instrument


def _instrument_by_code(db: Session, code: str) -> Instrument | None:
    return db.exec(select(Instrument).where(Instrument.market == BOND_MARKET, Instrument.ticker == code)).one_or_none()


def find_entry(db: Session, data: TesouroData | None, code: str) -> BondEntry:
    """The Treasury's entry, or the copy kept on an instrument already used."""
    parse_code(code)
    code = code.strip().upper()
    found = data.entry(code) if data is not None else None
    if found is not None:
        return found
    instrument = _instrument_by_code(db, code)
    if instrument is not None:
        return entry_of(instrument)
    raise BondNotFound("Título não encontrado no Tesouro Direto. Escolha o título pela busca.")


def search_item(entry: BondEntry, latest: date | None) -> BondSearchItem:
    return BondSearchItem(
        code=entry.code,
        name=entry.name,
        bond_type=entry.bond_type,
        maturity=entry.maturity,
        indexer=entry.family.indexer,
        coupons=entry.family.coupons,
        installments=bool(entry.family.installments),
        income_year=entry.income_year,
        active=latest is not None and entry.last_day == latest,
        first_day=entry.first_day,
        last_day=entry.last_day,
    )


def prices_of(db: Session, instrument_id: int, through: date | None = None) -> dict[date, Decimal]:
    query = select(DailyPrice.trading_date, DailyPrice.close).where(DailyPrice.instrument_id == instrument_id)
    if through is not None:
        query = query.where(DailyPrice.trading_date <= through)
    return {day: close for day, close in db.exec(query).all()}


def taxable_shares(db: Session, user_id: int, today: date | None = None) -> Callable[[int, date], Decimal]:
    """The part of each portfolio's Tesouro Selic that pays the custody
    fee on a day: the excess over R$ 10.000 of all its Selic bonds (a
    portfolio is one CPF), over their value."""
    today = today or date.today()
    values: dict[int, dict[date, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for instrument_id, movements in bond_instruments(db, user_id).items():
        instrument = db.get(Instrument, instrument_id)
        entry = entry_of(instrument)
        if entry.family.code != "LFT":
            continue
        prices = prices_of(db, instrument_id, today)
        by_portfolio: dict[int, list[Movement]] = defaultdict(list)
        for movement in movements:
            by_portfolio[movement.portfolio_id].append(movement)
        for portfolio_id, items in by_portfolio.items():
            first = min(m.movement_date for m in items)
            days = sorted(day for day in prices if day >= first)
            state = replay(items, prices, payments_of(instrument), entry, today, days=days)
            for day in days:
                values[portfolio_id][day] += state.snapshots[day].quantity * prices[day]
    shares: dict[int, tuple[list[date], list[Decimal]]] = {}
    for portfolio_id, by_day in values.items():
        days = sorted(by_day)
        shares[portfolio_id] = (
            days,
            [
                max(by_day[d] - ledger_module.SELIC_EXEMPT_STOCK, ZERO) / by_day[d] if by_day[d] > 0 else ZERO
                for d in days
            ],
        )

    def share(portfolio_id: int, day: date) -> Decimal:
        found = shares.get(portfolio_id)
        if found is None:
            return Decimal("1")
        index = bisect_right(found[0], day) - 1
        return found[1][index] if index >= 0 else Decimal("1")

    return share


def bond_ledger(
    db: Session,
    instrument: Instrument,
    movements: list[Movement],
    through: date | None = None,
    days=(),
    shares: Callable[[int, date], Decimal] | None = None,
    **checks,
) -> BondLedger:
    entry = entry_of(instrument)
    if shares is None and entry.family.code == "LFT" and movements:
        shares = taxable_shares(db, movements[0].user_id, through)
    return replay(
        movements,
        prices_of(db, instrument.id),
        payments_of(instrument),
        entry,
        through or date.today(),
        days=days,
        published_through=entry.last_day,
        taxable_share=shares,
        **checks,
    )


BONDS = AssetClass(
    movement_types=BOND_MOVEMENTS,
    not_found=BondNotFound,
    conflict=BondConflict,
    ledger=bond_ledger,
    currency_message="O Tesouro Direto usa uma plataforma em reais.",
)
user_movements = BONDS.user_movements
bond_instruments = BONDS.instruments
owns_bond = BONDS.owns


@financial_precision()
def movement_response(movement: Movement, instrument: Instrument) -> BondMovementResponse:
    amount = (movement.quantity * movement.unit_price).quantize(CENTS)
    kind = NAMES[movement.movement_type]
    net = (
        amount + movement.fees
        if kind == "purchase"
        else amount - movement.fees - movement.withholding_tax - movement.iof
    )
    return BondMovementResponse(
        id=movement.id,
        instrument_id=movement.instrument_id,
        portfolio_id=movement.portfolio_id,
        investment_account_id=movement.investment_account_id,
        code=instrument.ticker,
        movement_type=kind,
        movement_date=movement.movement_date,
        quantity=movement.quantity,
        unit_price=movement.unit_price,
        amount=amount,
        fees=movement.fees,
        withholding_tax=movement.withholding_tax,
        iof=movement.iof,
        net_amount=net,
        version=movement.version,
        created_at=movement.created_at,
    )


def _check_dates(entry: BondEntry, payload: BondMovementInput) -> None:
    if payload.movement_type == "coupon":
        # A coupon the Treasury's file lacks, typed from the statement.
        if not entry.family.coupons:
            raise ValueError("Este título não paga cupom de juros.")
        if payload.movement_date > entry.maturity + timedelta(days=7):
            raise ValueError(f"O título venceu em {entry.maturity:%d/%m/%Y}.")
        return
    if payload.movement_date >= entry.maturity:
        raise ValueError(f"O título vence em {entry.maturity:%d/%m/%Y}: a operação tem de ser antes disso.")
    if payload.movement_type == "purchase" and entry.first_day and payload.movement_date < entry.first_day - LOOKBACK:
        raise ValueError(f"O Tesouro Direto passou a vender este título em {entry.first_day:%d/%m/%Y}.")


def _quantity(
    db: Session, user_id: int, instrument: Instrument, payload: BondMovementInput, exclude_id: int | None = None
) -> Decimal:
    if payload.sell_all:
        movements = [
            m
            for m in user_movements(db, user_id, instrument.id)
            if m.id != exclude_id and m.movement_date <= payload.movement_date
        ]
        state = bond_ledger(db, instrument, movements, payload.movement_date)
        held = ledger_module.available(state, payload.portfolio_id, payload.investment_account_id)
        if held <= 0:
            raise ValueError(f"Não havia títulos para vender nesta plataforma em {payload.movement_date:%d/%m/%Y}.")
        return held.quantize(QUANTITY_PLACES, rounding=ROUND_DOWN).normalize()
    if payload.quantity is not None:
        return payload.quantity
    assert payload.amount is not None
    with localcontext() as ctx:
        ctx.prec = 50
        # The Treasury sells hundredths of a bond: the amount typed is rounded to them.
        return (payload.amount / payload.unit_price).quantize(CENTS, rounding=ROUND_HALF_EVEN).normalize()


def _values(
    db: Session, user_id: int, instrument: Instrument, payload: BondMovementInput, exclude_id: int | None = None
) -> dict:
    kind = payload.movement_type
    quantity = _quantity(db, user_id, instrument, payload, exclude_id)
    if quantity <= 0:
        raise ValueError("A quantidade de títulos tem de ser maior que zero.")
    return {
        "instrument_id": instrument.id,
        "portfolio_id": payload.portfolio_id,
        "investment_account_id": payload.investment_account_id,
        "movement_date": payload.movement_date,
        "movement_type": TYPES[kind],
        "quantity": quantity,
        "unit_price": payload.unit_price,
        "fees": payload.fees if kind != "coupon" else ZERO,
        "withholding_tax": payload.withholding_tax if kind != "purchase" else ZERO,
        "iof": payload.iof if kind == "sale" else ZERO,
        "tax_regime": None,
        "pension_plan": None,
        "market_check": "ok",
        "market_check_note": None,
    }


def _resolver(db: Session, user_id: int, payload: BondMovementInput, data: TesouroData | None):
    """The bond's instrument (with the Treasury's payments) and the movement's values, for ``BONDS``."""

    def resolve(exclude_id: int | None) -> tuple[Instrument, dict]:
        entry = find_entry(db, data, payload.code)
        _check_dates(entry, payload)
        payments = data.payments(entry) if data is not None and data.entry(entry.code) else None
        instrument = bond_instrument(db, entry, payments)
        db.flush()
        return instrument, _values(db, user_id, instrument, payload, exclude_id)

    return resolve


@financial_precision()
def create_bond_movement(
    db: Session, user_id: int, payload: CreateBondMovementRequest, data: TesouroData | None
) -> tuple[BondMovementResponse, bool]:
    return BONDS.create(db, user_id, payload, _resolver(db, user_id, payload, data), movement_response)


@financial_precision()
def correct_bond_movement(
    db: Session,
    user_id: int,
    movement_id: int,
    version: int,
    payload: BondMovementInput | None,
    data: TesouroData | None,
) -> BondMovementResponse | None:
    """Edit (with a payload) or delete a movement; the history must still add up."""
    resolve = _resolver(db, user_id, payload, data) if payload is not None else None
    return BONDS.correct(db, user_id, movement_id, version, payload, resolve, movement_response)


def held_bonds(db: Session, user_id: int, query: str = "") -> list[BondSearchItem]:
    """Bonds held today, each with the portfolios and platforms that hold
    them: what a sale can come from."""
    words = normalize(query).replace("+", " ").split()
    held = []
    for instrument_id, movements in bond_instruments(db, user_id).items():
        instrument = db.get(Instrument, instrument_id)
        entry = entry_of(instrument)
        text = normalize(f"{entry.name} {entry.maturity:%d/%m/%Y}").replace("+", " ")
        if not all(word in text for word in words):
            continue
        lots = bond_ledger(db, instrument, movements).lots
        holdings = [
            BondHolding(portfolio_id=key[0], investment_account_id=key[1])
            for key, items in sorted(lots.items())
            if any(lot.quantity > 0 for lot in items)
        ]
        if holdings:
            held.append(search_item(entry, None).model_copy(update={"holdings": holdings, "active": True}))
    return sorted(held, key=lambda item: (item.bond_type, item.maturity))


def bond_quote(db: Session, data: TesouroData | None, code: str, day: date, side: str) -> BondQuoteResponse:
    """The prices of a day (or the last day before it) for the form."""
    entry = find_entry(db, data, code)
    found = data.quote_on(entry, day) if data is not None else None
    if found is None:
        instrument = _instrument_by_code(db, entry.code)
        row = None
        if instrument is not None:
            row = db.exec(
                select(DailyPrice)
                .where(
                    DailyPrice.instrument_id == instrument.id,
                    DailyPrice.trading_date <= day,
                    DailyPrice.trading_date >= day - timedelta(days=7),
                )
                .order_by(DailyPrice.trading_date.desc())
                .limit(1)
            ).first()
        if row is None:
            raise BondNotFound(
                f"O Tesouro ainda não publicou o preço deste título em {day:%d/%m/%Y}. Informe o preço do extrato."
            )
        extra = json.loads(row.raw_data or "{}")
        decimal = lambda key: Decimal(extra[key]) if extra.get(key) else None  # noqa: E731
        quote = BondQuoteResponse(
            code=entry.code,
            quote_date=row.trading_date,
            sell_price=row.close,
            buy_price=decimal("buy_price"),
            buy_rate=decimal("buy_rate"),
            sell_rate=decimal("sell_rate"),
        )
    else:
        quote = BondQuoteResponse(
            code=entry.code,
            quote_date=found.day,
            buy_price=found.buy_price,
            sell_price=found.sell_price,
            buy_rate=found.buy_rate,
            sell_rate=found.sell_rate,
        )
    price = quote.buy_price if side == "buy" else quote.sell_price
    quote.suggested_price = format(price.normalize(), "f") if price is not None else None
    return quote


@financial_precision()
def bond_available(
    db: Session,
    user_id: int,
    code: str,
    portfolio_id: int,
    account_id: int,
    day: date,
    price: Decimal | None = None,
    quantity: Decimal | None = None,
    amount: Decimal | None = None,
    sell_all: bool = False,
    exclude_id: int | None = None,
) -> BondAvailableResponse:
    """Bonds of a portfolio and platform on ``day`` and, with the sale's
    price and quantity (or amount, or ``sell_all``), the IR, IOF and custody
    fee it would withhold."""
    instrument = _instrument_by_code(db, code.strip().upper())
    if instrument is None:
        return BondAvailableResponse(quantity=ZERO)
    entry = entry_of(instrument)
    movements = [m for m in user_movements(db, user_id, instrument.id) if m.movement_date <= day and m.id != exclude_id]
    state = bond_ledger(db, instrument, movements, day)
    held = ledger_module.available(state, portfolio_id, account_id)
    prices = prices_of(db, instrument.id, day)
    last = max(prices) if prices else None
    last_price = prices[last] if last else None
    tax = iof = custody = None
    if price is not None and (sell_all or quantity is not None or amount is not None):
        wanted = held if sell_all else min(quantity if quantity is not None else (amount / price).quantize(CENTS), held)
        tax, iof, custody = (
            value.quantize(CENTS) for value in sale_estimate(state, portfolio_id, account_id, wanted, price, day, entry)
        )
    return BondAvailableResponse(
        quantity=held.normalize(),
        price=last_price,
        quote_date=last,
        value=(held * last_price).quantize(CENTS) if last_price else None,
        tax=tax,
        iof=iof,
        custody=custody,
        matured_on=state.matured_on,
    )


@financial_precision()
def bond_position(
    db: Session,
    instrument: Instrument,
    movements: list[Movement],
    today: date | None = None,
    shares: Callable[[int, date], Decimal] | None = None,
) -> PositionResponse | None:
    today = today or date.today()
    if not movements:
        return None
    state = bond_ledger(db, instrument, movements, today, shares=shares)
    quantity, cost = state.quantity, state.cost
    if quantity <= 0:
        return None
    prices = prices_of(db, instrument.id, today)
    days = sorted(prices)
    price = prices[days[-1]] if days else None
    previous = prices[days[-2]] if len(days) > 1 else None
    value = quantity * price if price is not None else None
    entry = entry_of(instrument)
    change = price - previous if price is not None and previous else None
    return tidy(
        PositionResponse(
            opened_on=min(m.movement_date for m in movements),
            instrument_id=instrument.id,
            ticker=entry.name,
            market=instrument.market,
            quantity=quantity.normalize(),
            acquisition_cost=cost,
            last_close=price,
            last_trading_date=days[-1] if days else None,
            market_value=value,
            currency="BRL",
            sync=sync_state(db, instrument.id),
            # Before income tax and the custody fee, like a fund's: what
            # coupons, sales and maturity withheld is taken when it happens.
            economic_result=state.realized + value - cost if value is not None else None,
            realized_result=state.realized,
            net_purchases=state.purchases,
            distributions_accounted=state.income,
            daily_change=change,
            daily_change_percentage=change / previous if change is not None else None,
            daily_change_date=days[-1] if change is not None else None,
            asset_class="government_bond",
            name=entry.name,
        )
    )


def bond_positions(
    db: Session,
    user_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    instrument_id: int | None = None,
) -> list[PositionResponse]:
    shares = None  # The custody fee's shares, computed once there is a bond to value.

    def position(instrument: Instrument, movements: list[Movement]) -> PositionResponse | None:
        nonlocal shares
        shares = shares or taxable_shares(db, user_id)
        return bond_position(db, instrument, movements, shares=shares)

    return BONDS.positions(db, user_id, position, portfolio_id, investment_account_id, instrument_id)


@financial_precision()
def bond_closed_positions(db: Session, user_id: int, portfolio_id: int | None = None) -> list[ClosedPositionResponse]:
    closed = []
    grouped = bond_instruments(db, user_id, portfolio_id)
    shares = taxable_shares(db, user_id) if grouped else None
    for instrument_id, movements in grouped.items():
        instrument = db.get(Instrument, instrument_id)
        state = bond_ledger(db, instrument, movements, shares=shares)
        if state.quantity > 0 or not (state.sales or state.matured_on):
            continue
        entry = entry_of(instrument)
        # Closed, the result is after what was withheld: IR, IOF and B3's
        # custody fee, of sales, coupons and maturity.
        taxes = state.taxes + state.custody_paid
        trades = [m for m in movements if m.movement_type in (PURCHASE, SALE)]
        closed.append(
            ClosedPositionResponse(
                instrument_id=instrument_id,
                ticker=entry.name,
                currency="BRL",
                opened_on=min(m.movement_date for m in trades),
                closed_on=max([m.movement_date for m in trades] + ([state.matured_on] if state.matured_on else [])),
                purchases=state.purchases,
                sales=state.proceeds,
                average_purchase_price=None,
                average_sale_price=None,
                distributions=state.income,
                result=state.realized - taxes,
                taxes=taxes,
                asset_class="government_bond",
                name=entry.name,
            )
        )
    return tidy(closed)


__all__ = [
    "BondConflict",
    "BondLedgerError",
    "BondNotFound",
    "bond_available",
    "bond_closed_positions",
    "bond_positions",
    "bond_quote",
    "correct_bond_movement",
    "create_bond_movement",
    "held_bonds",
    "is_bond",
    "owns_bond",
    "search_item",
]
