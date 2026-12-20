"""Bank-issued fixed income: titles, movements, positions on the curve. The
details page is in ``details``.

An instrument of market ``BANCO`` is a title: product, issuer and the
terms (``ledger.BankTerms``), kept in ``metadata_json`` with the issuer
as IF.data described it on the first application (name, conglomerate,
guarantor). Two applications with the same terms are the same title, lots
of their own. Nothing is downloaded per title: the value comes from the CDI
and IPCA already stored (``benchmark_quotes``).
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session, select

from ..core.asset_movements import AssetClass, metadata_of, tidy, upsert_instrument
from ..core.decimals import financial_precision
from ..core.time_weighted import Step, chained_return
from ..market.benchmarks import CDI, IPCA
from ..models import (
    BANK_MARKET,
    BANK_MOVEMENTS,
    BenchmarkQuote,
    Instrument,
    Movement,
    utc_now,
)
from ..schemas import (
    BankAvailableResponse,
    BankHolding,
    BankIssuerItem,
    BankMovementInput,
    BankMovementResponse,
    BankTermsInput,
    BankTitleItem,
    ClosedPositionResponse,
    CreateBankMovementRequest,
    PositionResponse,
    SyncStateResponse,
)
from ..sources.bank_issuers import STATUS_NAMES, BankIssuers, Issuer
from ..sources.cvm_funds import digits
from . import ledger as ledger_module
from .ledger import (
    BUY,
    REDEEM,
    REDEEM_ALL,
    BankLedger,
    BankLedgerError,
    BankTerms,
    Curve,
    DayFlows,
    redemption_estimate,
    replay,
    short_issuer,
)

ZERO = Decimal("0")
ONE = Decimal("1")
CENTS = Decimal("0.01")
TYPES = {"application": BUY, "redemption": REDEEM, "full_redemption": REDEEM_ALL}
NAMES = {value: key for key, value in TYPES.items()}
ASSET_CLASS = "private_credit"
# A title is registered up to this long: beyond, a typo in the maturity.
MAX_TERM = timedelta(days=366 * 40)
# Business days the history goes on after a title is closed, as the financial evolution does.
CLOSED_TAIL_DAYS = 5


class BankNotFound(LookupError):
    pass


class BankConflict(Exception):
    pass


def is_bank(instrument: Instrument | None) -> bool:
    return instrument is not None and instrument.market == BANK_MARKET


def terms_of(instrument: Instrument) -> BankTerms:
    data = metadata_of(instrument)
    if not data.get("product"):
        raise BankNotFound("Título sem cadastro.")
    return BankTerms.from_metadata(data)


def issuer_of(instrument: Instrument) -> Issuer | None:
    data = metadata_of(instrument).get("issuer_registry")
    return Issuer.from_metadata(data) if data else None


def issuer_item(issuer: Issuer) -> BankIssuerItem:
    return BankIssuerItem(
        cnpj=issuer.code,
        name=issuer.name,
        segment=issuer.segment,
        sr=issuer.sr,
        status=issuer.status,
        status_name=STATUS_NAMES.get(issuer.status or ""),
        group=issuer.group,
        group_name=issuer.group_name,
        financial_conglomerate=issuer.financial_conglomerate,
        prudential_conglomerate=issuer.prudential_conglomerate,
        guarantor=issuer.guarantor,
        period=issuer.period,
    )


def liquidated_on(instrument: Instrument) -> date | None:
    """The day the issuer's liquidation was decreed, when recorded on the title."""
    value = metadata_of(instrument).get("liquidated_on")
    return date.fromisoformat(value) if value else None


# How a group names its indexer: the form's options.
INDEXER_LABELS = {"prefixado": "Prefixado", "cdi": "% do CDI", "cdi_spread": "CDI + taxa", "ipca": "IPCA + taxa"}


def group_of(terms: BankTerms) -> tuple[str, str, str]:
    """The lists' group of a title: its product, issuer (CNPJ) and indexer,
    whatever the rate and the maturity. The lists expand it into its titles,
    each named by what sets it apart there: rate and maturity."""
    key = "-".join((terms.product, terms.issuer, terms.indexer))
    name = f"{terms.product} {short_issuer(terms.issuer_name)} · {INDEXER_LABELS[terms.indexer]}"
    return key, name, f"{terms.rate_label} · {terms.maturity:%m/%Y}"


def curve(db: Session, start: date, end: date | None = None) -> Curve:
    """CDI and IPCA stored, from a little before ``start``."""
    end = end or date.today()
    rows = db.exec(
        select(BenchmarkQuote.benchmark, BenchmarkQuote.day, BenchmarkQuote.value).where(
            BenchmarkQuote.benchmark.in_((CDI, IPCA)),
            BenchmarkQuote.day >= start.replace(day=1) - timedelta(days=62),
            BenchmarkQuote.day <= end,
        )
    ).all()
    cdi = {day: value for code, day, value in rows if code == CDI}
    ipca = {day: value for code, day, value in rows if code == IPCA}
    return Curve(cdi, ipca)


def _apply_terms(instrument: Instrument, terms: BankTerms, issuer: Issuer | None) -> None:
    instrument.asset_class = ASSET_CLASS
    instrument.instrument_type = terms.product
    instrument.classification_source = "user"
    instrument.classification_updated_at = utc_now()
    instrument.name = terms.name
    previous = metadata_of(instrument)
    kept = previous.get("issuer_registry")
    metadata = terms.as_metadata() | {"issuer_registry": kept or (issuer.as_metadata() if issuer else None)}
    if previous.get("liquidated_on"):
        metadata["liquidated_on"] = previous["liquidated_on"]
    instrument.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)


def bank_instrument(db: Session, terms: BankTerms, issuer: Issuer | None) -> Instrument:
    instrument = upsert_instrument(db, BANK_MARKET, terms.code, ASSET_CLASS)
    _apply_terms(instrument, terms, issuer)
    db.add(instrument)
    return instrument


def resolve_terms(
    db: Session, issuers: BankIssuers | None, payload: BankTermsInput, day: date
) -> tuple[BankTerms, Issuer | None]:
    """The terms typed, with the issuer of the Central Bank's registry."""
    cnpj = digits(payload.issuer_cnpj)[:8].zfill(8)
    issuer = issuers.issuer(cnpj, day) if issuers is not None else None
    if issuer is None:
        # A title already registered keeps its issuer's name.
        known = db.exec(
            select(Instrument).where(Instrument.market == BANK_MARKET, Instrument.ticker.like(f"%-{cnpj}-%"))
        ).first()
        if known is None:
            raise BankNotFound("Emissor não encontrado no cadastro do Banco Central. Escolha o emissor pela busca.")
        name = terms_of(known).issuer_name
    else:
        name = issuer.name
    if payload.maturity <= day:
        raise ValueError("O vencimento tem de ser depois da data da aplicação.")
    if payload.maturity - day > MAX_TERM:
        raise ValueError("Confira o vencimento: mais de 40 anos depois da aplicação.")
    if payload.rate <= 0 and payload.indexer in ("prefixado", "cdi"):
        raise ValueError("Informe a taxa do título.")
    terms = BankTerms(
        product=payload.product,
        issuer=cnpj,
        issuer_name=name,
        indexer=payload.indexer,
        # By unit, the rate is each purchase's (``Movement.rate``), not the title's.
        rate=ZERO if payload.by_unit else payload.rate.normalize(),
        maturity=payload.maturity,
        daily_liquidity=payload.daily_liquidity,
        by_unit=payload.by_unit,
    )
    return terms, issuer


def bank_ledger(
    db: Session,
    instrument: Instrument,
    movements: list[Movement],
    through: date | None = None,
    days=(),
    rates: Curve | None = None,
    **checks,
) -> BankLedger:
    through = through or date.today()
    terms = terms_of(instrument)
    if rates is None:
        first = min((m.movement_date for m in movements), default=through)
        rates = curve(db, first, through)
    return replay(movements, terms, rates, through, days=days, liquidated_on=liquidated_on(instrument), **checks)


BANK = AssetClass(
    movement_types=BANK_MOVEMENTS,
    not_found=BankNotFound,
    conflict=BankConflict,
    ledger=bank_ledger,
    currency_message="Emissões bancárias usam uma plataforma em reais.",
)
user_movements = BANK.user_movements
bank_instruments = BANK.instruments
owns_bank = BANK.owns


@financial_precision()
def movement_response(movement: Movement, instrument: Instrument) -> BankMovementResponse:
    amount = (movement.quantity * movement.unit_price).quantize(CENTS)
    kind = NAMES[movement.movement_type]
    net = amount + movement.fees if kind == "application" else amount - movement.withholding_tax - movement.iof
    terms = terms_of(instrument)
    by_price = terms.by_unit and movement.movement_type != REDEEM_ALL
    return BankMovementResponse(
        id=movement.id,
        instrument_id=movement.instrument_id,
        portfolio_id=movement.portfolio_id,
        investment_account_id=movement.investment_account_id,
        code=instrument.ticker,
        kind=terms.kind,
        movement_type=kind,
        movement_date=movement.movement_date,
        amount=amount,
        quantity=movement.quantity if by_price else None,
        unit_price=movement.unit_price if by_price else None,
        rate=movement.rate,
        withholding_tax=movement.withholding_tax,
        iof=movement.iof,
        net_amount=net,
        version=movement.version,
        created_at=movement.created_at,
    )


def _target(db: Session, issuers: BankIssuers | None, payload: BankMovementInput) -> Instrument:
    if payload.movement_type == "application" and payload.terms is not None:
        terms, issuer = resolve_terms(db, issuers, payload.terms, payload.movement_date)
        instrument = bank_instrument(db, terms, issuer)
        db.flush()
        return instrument
    instrument = db.get(Instrument, payload.instrument_id)
    if not is_bank(instrument):
        raise BankNotFound("Título não encontrado.")
    return instrument


def _check_dates(terms: BankTerms, payload: BankMovementInput) -> None:
    if payload.movement_date >= terms.maturity:
        raise ValueError(
            f"O título vence em {terms.maturity:%d/%m/%Y}: a operação tem de ser antes disso; "
            "o vencimento é resgatado sozinho."
        )
    by_price = payload.quantity is not None
    if terms.by_unit and not by_price and payload.movement_type != "full_redemption":
        raise ValueError("Este título é operado por quantidade e PU: informe os dois.")
    if not terms.by_unit and by_price:
        raise ValueError("Para informar a quantidade e o PU, cadastre o título como comprado no mercado secundário.")


def _purchase_rate(terms: BankTerms, payload: BankMovementInput) -> Decimal | None:
    """The rate of a purchase by unit: typed with it, or the terms' of a new title."""
    if not terms.by_unit or payload.movement_type != "application":
        return None
    rate = payload.rate if payload.rate is not None else payload.terms.rate if payload.terms is not None else None
    if rate is None or (rate <= 0 and terms.indexer in ("prefixado", "cdi")):
        raise ValueError("Informe a taxa da compra.")
    return rate.normalize()


def _values(instrument: Instrument, payload: BankMovementInput) -> dict:
    kind = payload.movement_type
    # Stored as quantity × unit price: the amount at R$ 1, or the units at their PU.
    quantity, price = (payload.quantity, payload.unit_price) if payload.quantity is not None else (payload.amount, ONE)
    return {
        "instrument_id": instrument.id,
        "portfolio_id": payload.portfolio_id,
        "investment_account_id": payload.investment_account_id,
        "movement_date": payload.movement_date,
        "movement_type": TYPES[kind],
        "quantity": quantity,
        "unit_price": price,
        "fees": ZERO,
        "withholding_tax": payload.withholding_tax if kind != "application" else ZERO,
        "iof": payload.iof if kind != "application" else ZERO,
        "rate": _purchase_rate(terms_of(instrument), payload),
        "tax_regime": None,
        "pension_plan": None,
        "market_check": "ok",
        "market_check_note": None,
    }


def _resolver(db: Session, payload: BankMovementInput, issuers: BankIssuers | None):
    """The title's instrument and the movement's values, for ``BANK``."""

    def resolve(exclude_id: int | None) -> tuple[Instrument, dict]:
        instrument = _target(db, issuers, payload)
        _check_dates(terms_of(instrument), payload)
        return instrument, _values(instrument, payload)

    return resolve


@financial_precision()
def create_bank_movement(
    db: Session, user_id: int, payload: CreateBankMovementRequest, issuers: BankIssuers | None
) -> tuple[BankMovementResponse, bool]:
    return BANK.create(db, user_id, payload, _resolver(db, payload, issuers), movement_response)


@financial_precision()
def correct_bank_movement(
    db: Session,
    user_id: int,
    movement_id: int,
    version: int,
    payload: BankMovementInput | None,
    issuers: BankIssuers | None,
) -> BankMovementResponse | None:
    """Edit (with a payload) or delete a movement; the history must still add up."""
    resolve = _resolver(db, payload, issuers) if payload is not None else None
    return BANK.correct(db, user_id, movement_id, version, payload, resolve, movement_response)


def title_item(instrument: Instrument, holdings: list[BankHolding] | None = None) -> BankTitleItem:
    terms = terms_of(instrument)
    return BankTitleItem(
        instrument_id=instrument.id,
        code=instrument.ticker,
        name=terms.name,
        product=terms.product,
        kind=terms.kind,
        issuer_cnpj=terms.issuer,
        issuer_name=terms.issuer_name,
        indexer=terms.indexer,
        rate=terms.rate,
        rate_label=terms.rate_label,
        maturity=terms.maturity,
        daily_liquidity=terms.daily_liquidity,
        by_unit=terms.by_unit,
        holdings=holdings or [],
    )


def held_titles(db: Session, user_id: int, held_only: bool = True) -> list[BankTitleItem]:
    """The investor's titles (held today, by default), each with the
    portfolios and platforms that hold it: what a redemption can come from."""
    result = []
    today = date.today()
    for instrument_id, movements in bank_instruments(db, user_id).items():
        instrument = db.get(Instrument, instrument_id)
        state = bank_ledger(db, instrument, movements, today)
        holdings = [
            BankHolding(portfolio_id=key[0], investment_account_id=key[1])
            for key, lots in sorted(state.lots.items())
            if any(lot.units > 0 for lot in lots)
        ]
        if holdings or not held_only:
            result.append(title_item(instrument, holdings))
    return sorted(result, key=lambda item: (item.maturity, item.name))


@financial_precision()
def bank_available(
    db: Session,
    user_id: int,
    instrument_id: int,
    portfolio_id: int,
    account_id: int,
    day: date,
    amount: Decimal | None = None,
    whole: bool = False,
    exclude_id: int | None = None,
    quantity: Decimal | None = None,
    unit_price: Decimal | None = None,
) -> BankAvailableResponse:
    """What a title is worth on the curve, and what a redemption of
    ``amount`` (or of ``quantity`` at ``unit_price``, a title by unit
    price) would withhold."""
    instrument = db.get(Instrument, instrument_id)
    if not is_bank(instrument):
        raise BankNotFound("Título não encontrado.")
    terms = terms_of(instrument)
    movements = [m for m in user_movements(db, user_id, instrument_id) if m.movement_date <= day and m.id != exclude_id]
    state = bank_ledger(db, instrument, movements, day)
    at = min(day, terms.maturity)
    lots = ledger_module.scope_lots(state, portfolio_id, account_id)
    value = ledger_module.available(state, portfolio_id, account_id, at)
    cost = sum((lot.cost for lot in lots), ZERO)
    held = state.quantity(lots) if terms.by_unit else None
    tax = iof = None
    if state.matured_on is None and value > 0:
        if terms.by_unit and quantity is not None and unit_price is not None and not whole:
            units = min(quantity, held or ZERO)
            estimate = redemption_estimate(
                state, terms, portfolio_id, account_id, units * unit_price, day, quantity=units
            )
            tax, iof = (part.quantize(CENTS) for part in estimate)
        elif whole or amount is not None:
            wanted = value if whole and amount is None else min(amount, value) if not whole else amount
            tax, iof = (
                part.quantize(CENTS)
                for part in redemption_estimate(state, terms, portfolio_id, account_id, wanted, day, whole)
            )
    unit = ledger_module.unit_value(state, lots, at)
    return BankAvailableResponse(
        value=value.quantize(CENTS),
        cost=cost.quantize(CENTS),
        quantity=held,
        unit_value=unit.quantize(Decimal("1e-8")) if unit is not None else None,
        tax=tax,
        iof=iof,
        matured_on=state.matured_on,
    )


def _price_day(terms: BankTerms, rates: Curve, movements: list[Movement], today: date) -> date:
    """Skip flat CDB days, keeping operations and maturity on their actual dates."""
    if terms.product != "CDB" or terms.indexer == "ipca" or today >= terms.maturity:
        return today
    moved = {m.movement_date for m in movements}
    while today not in moved and not rates.business(today):
        today -= timedelta(days=1)
    return today


def _ready() -> SyncStateResponse:
    return SyncStateResponse(status="ready")


@financial_precision()
def bank_position(
    db: Session,
    instrument: Instrument,
    movements: list[Movement],
    today: date | None = None,
    rates: Curve | None = None,
) -> PositionResponse | None:
    today = today or date.today()
    if not movements:
        return None
    terms = terms_of(instrument)
    if rates is None:
        rates = curve(db, min(m.movement_date for m in movements), today)
    day = _price_day(terms, rates, movements, today)
    previous = ledger_module.previous_business(day)
    state = bank_ledger(db, instrument, movements, day, days=[previous, day], rates=rates)
    if state.matured_on is not None or not state.open_lots():
        return None
    group = group_of(terms)
    value = state.value(day)
    cost = state.cost
    before = state.snapshots.get(previous)
    # Only a day without applications or redemptions: the change is the curve's.
    change = (
        value - before.value if before is not None and before.value > 0 and abs(before.cost - cost) < CENTS else None
    )
    return tidy(
        PositionResponse(
            opened_on=min(m.movement_date for m in movements),
            instrument_id=instrument.id,
            ticker=terms.name,
            market=instrument.market,
            quantity=ONE,
            acquisition_cost=cost,
            last_close=value,
            last_trading_date=day,
            market_value=value,
            currency="BRL",
            sync=_ready(),
            economic_result=state.realized + value - cost,
            realized_result=state.realized,
            net_purchases=state.purchases,
            daily_change=change,
            daily_change_percentage=change / before.value if change is not None else None,
            daily_change_date=day if change is not None else None,
            # The curve always has a value: only a movement leaves no change.
            daily_change_applies=change is not None,
            asset_class=ASSET_CLASS,
            product=terms.kind,
            name=terms.name,
            group_key=group[0],
            group_name=group[1],
            group_member_name=group[2],
        )
    )


def bank_positions(
    db: Session,
    user_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    instrument_id: int | None = None,
) -> list[PositionResponse]:
    return BANK.positions(
        db,
        user_id,
        lambda instrument, movements: bank_position(db, instrument, movements),
        portfolio_id,
        investment_account_id,
        instrument_id,
    )


@financial_precision()
def bank_closed_positions(db: Session, user_id: int, portfolio_id: int | None = None) -> list[ClosedPositionResponse]:
    closed = []
    today = date.today()
    for instrument_id, movements in bank_instruments(db, user_id, portfolio_id).items():
        instrument = db.get(Instrument, instrument_id)
        terms = terms_of(instrument)
        rates = curve(db, min(m.movement_date for m in movements), today)
        days = _days(movements, terms, rates, today)
        state = bank_ledger(db, instrument, movements, today, days=days, rates=rates)
        if state.open_lots() or not (state.redemptions or state.matured_on):
            continue
        group = group_of(terms)
        closed.append(
            ClosedPositionResponse(
                instrument_id=instrument_id,
                ticker=terms.name,
                currency="BRL",
                opened_on=min(m.movement_date for m in movements),
                # Matured only if something was still held then: the maturity closed it.
                closed_on=max([m.movement_date for m in movements] + ([state.matured_on] if state.maturities else [])),
                purchases=state.purchases,
                sales=state.proceeds,
                average_purchase_price=None,
                average_sale_price=None,
                distributions=ZERO,
                result=state.realized - state.taxes,
                taxes=state.taxes,
                result_percentage=_returns(state, days)[1],
                asset_class=ASSET_CLASS,
                product=terms.kind,
                name=terms.name,
                group_key=group[0],
                group_name=group[1],
                group_member_name=group[2],
            )
        )
    return tidy(closed)


def _days(movements: list[Movement], terms: BankTerms, rates: Curve, today: date) -> list[date]:
    """Every business day from the first application to today, and the days
    of the operations: what the history and the time-weighted return walk.
    A title redeemed in full or matured ends ``CLOSED_TAIL_DAYS`` business
    days after it, as the financial evolution of any investment does."""
    first = min(m.movement_date for m in movements)
    moved = {m.movement_date for m in movements}
    days = [first + timedelta(days=offset) for offset in range((today - first).days + 1)]
    days = [d for d in days if rates.business(d) or d in moved or d == today]
    state = replay(movements, terms, rates, today)
    if state.open_lots():
        return days
    # Matured only if something was still held then: the maturity closed it.
    closings = [r.movement.movement_date for r in state.redemptions] + [event.day for event in state.maturities]
    if not closings:
        return days
    closed = max(closings)
    after = [d for d in days if d > closed and rates.business(d)]
    end = after[CLOSED_TAIL_DAYS - 1] if len(after) >= CLOSED_TAIL_DAYS else today
    return [d for d in days if d <= end]


def _returns(state: BankLedger, days: list[date]) -> tuple[Decimal | None, Decimal | None]:
    """The time-weighted return on the curve, before and after the IR and
    IOF the redemptions withheld."""
    steps = []
    for day in days:
        snapshot = state.snapshots.get(day)
        if snapshot is None:
            continue
        flow = state.flows.get(day, DayFlows())
        steps.append(Step(value=snapshot.value, purchases=flow.purchases, sales=flow.sales, kept=flow.kept))
    # Applied at the curve of the day: it earns from the next one.
    return chained_return(steps, at_value=True), chained_return(steps, net=True, at_value=True)


__all__ = [
    "BankConflict",
    "BankLedgerError",
    "BankNotFound",
    "bank_available",
    "bank_closed_positions",
    "bank_positions",
    "correct_bank_movement",
    "create_bank_movement",
    "held_titles",
    "is_bank",
    "issuer_item",
    "owns_bank",
]
