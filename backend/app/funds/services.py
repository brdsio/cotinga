"""Funds and pension plans: the registry entry, movements and positions.
The details page is in ``details`` and the quota sync in ``sync``.

An instrument of market ``CVM`` is a quota series of CVM's registry; its
code is the CNPJ of the class (plus the subclass). The registry's entry is
copied to the instrument when a movement is registered, so positions and
details never depend on the registry being downloaded.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal, localcontext

from sqlmodel import Session, select

from ..core.asset_movements import AssetClass, sync_state, tidy, upsert_instrument
from ..core.decimals import financial_precision
from ..models import (
    FUND_MARKET,
    FUND_MOVEMENTS,
    DailyPrice,
    FundRedemptionTerms,
    FundTaxRegime,
    Instrument,
    Movement,
    utc_now,
)
from ..schemas import (
    ClosedPositionResponse,
    CreateFundMovementRequest,
    FundAvailableResponse,
    FundHolding,
    FundMovementInput,
    FundMovementResponse,
    FundQuoteResponse,
    FundSearchItem,
    FundTaxRegimeRequest,
    PositionResponse,
    RedemptionTermsRequest,
    RedemptionTermsResponse,
)
from ..sources.cvm_funds import (
    FIP_TYPE,
    PENSION_REGIMES,
    FundData,
    FundDataUnavailable,
    FundEntry,
    RedemptionTerms,
    digits,
    format_cnpj,
    fund_key,
    normalize,
    parse_key,
    short_name,
)
from . import ledger as ledger_module
from .ledger import FundLedger, FundLedgerError, amount_of, replay

ZERO = Decimal("0")
SOURCE = "cvm_inf_diario"
# A FIP's quota: its last four-month report's, repeated on the CDI's days.
FIP_SOURCE = "cvm_inf_quadrimestral_fip"
# Before a FIP's first report: the quota its movements were registered at.
FIP_MOVEMENT_SOURCE = "fip_movement_quota"
QUANTITY_PLACES = Decimal("1e-12")


class FundNotFound(LookupError):
    pass


class FundConflict(Exception):
    pass


def is_fund(instrument: Instrument | None) -> bool:
    return instrument is not None and instrument.market == FUND_MARKET


def entry_of(instrument: Instrument) -> FundEntry:
    data = json.loads(instrument.metadata_json or "{}")
    if not data.get("cnpj"):
        cnpj, subclass = parse_key(instrument.ticker)
        data = {
            "cnpj": cnpj,
            "subclass": subclass,
            "name": instrument.name or format_cnpj(cnpj),
            "pension": instrument.instrument_type == "PENSION_FUND",
        }
    return FundEntry.from_metadata(data)


def product_of(instrument: Instrument) -> str:
    return "pension" if instrument.instrument_type == "PENSION_FUND" else "fund"


def registry_regime(instrument: Instrument) -> str | None:
    """A fund's tax table inferred from its registry; a pension plan's is per contribution."""
    return None if product_of(instrument) == "pension" else entry_of(instrument).tax_regime


def regime_of(db: Session, user_id: int | None, instrument: Instrument) -> str | None:
    """A fund's tax table: the investor's, else the registry's."""
    registry = registry_regime(instrument)
    if registry is None or user_id is None:
        return registry
    own = db.exec(
        select(FundTaxRegime.tax_regime).where(
            FundTaxRegime.user_id == user_id, FundTaxRegime.instrument_id == instrument.id
        )
    ).one_or_none()
    return own or registry


def _apply_entry(instrument: Instrument, entry: FundEntry) -> None:
    instrument.asset_class = "fund"
    instrument.instrument_type = "PENSION_FUND" if entry.pension else "FUND"
    instrument.classification_source = "cvm"
    instrument.classification_updated_at = utc_now()
    instrument.name = entry.name[:200]
    # CVM's redemption terms come from another file (``_apply_terms``): kept.
    terms = json.loads(instrument.metadata_json or "{}").get("redemption_terms")
    metadata = entry.as_metadata() | ({"redemption_terms": terms} if terms else {})
    instrument.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)


def _terms_response(terms: RedemptionTerms | FundRedemptionTerms | None, source: str) -> RedemptionTermsResponse | None:
    if terms is None:
        return None
    closed = getattr(terms, "closed", False)
    return RedemptionTermsResponse(
        conversion_days=None if closed else terms.conversion_days,
        payment_days=None if closed else terms.payment_days,
        closed=closed,
        closes_on=getattr(terms, "closes_on", None),
        business_days=terms.business_days,
        source=source,
        reported_on=getattr(terms, "reported_on", None),
    )


def redemption_terms_of(
    db: Session, user_id: int, instrument: Instrument
) -> tuple[RedemptionTermsResponse | None, RedemptionTermsResponse | None]:
    """The terms in force (the investor's, else CVM's) and CVM's own: what a
    liquidity report counts on."""
    cvm = _terms_response(
        RedemptionTerms.from_metadata(json.loads(instrument.metadata_json or "{}").get("redemption_terms")), "cvm"
    )
    own = db.exec(
        select(FundRedemptionTerms).where(
            FundRedemptionTerms.user_id == user_id, FundRedemptionTerms.instrument_id == instrument.id
        )
    ).one_or_none()
    return (_terms_response(own, "user") or cvm), cvm


def _owned_fund(db: Session, user_id: int, instrument_id: int) -> Instrument:
    instrument = db.get(Instrument, instrument_id)
    if instrument is None or not is_fund(instrument) or not owns_fund(db, user_id, instrument_id):
        raise FundNotFound("Investimento não encontrado.")
    return instrument


def set_redemption_terms(
    db: Session, user_id: int, instrument_id: int, payload: RedemptionTermsRequest
) -> RedemptionTermsResponse:
    _owned_fund(db, user_id, instrument_id)
    row = db.exec(
        select(FundRedemptionTerms).where(
            FundRedemptionTerms.user_id == user_id, FundRedemptionTerms.instrument_id == instrument_id
        )
    ).one_or_none()
    row = row or FundRedemptionTerms(
        user_id=user_id, instrument_id=instrument_id, conversion_days=0, payment_days=0, business_days=True
    )
    row.conversion_days, row.payment_days = payload.conversion_days or 0, payload.payment_days or 0
    row.closed, row.closes_on = payload.closed, payload.closes_on
    row.business_days, row.updated_at = payload.business_days, utc_now()
    db.add(row)
    db.commit()
    return _terms_response(row, "user")


def clear_redemption_terms(db: Session, user_id: int, instrument_id: int) -> None:
    """Back to CVM's terms."""
    _owned_fund(db, user_id, instrument_id)
    row = db.exec(
        select(FundRedemptionTerms).where(
            FundRedemptionTerms.user_id == user_id, FundRedemptionTerms.instrument_id == instrument_id
        )
    ).one_or_none()
    if row is not None:
        db.delete(row)
        db.commit()


def set_tax_regime(db: Session, user_id: int, instrument_id: int, payload: FundTaxRegimeRequest) -> None:
    """The investor's table for a fund; the registry's again when they pick it."""
    instrument = _owned_fund(db, user_id, instrument_id)
    if product_of(instrument) == "pension":
        raise FundNotFound("Em previdência, a tabela é escolhida em cada aporte.")
    row = db.exec(
        select(FundTaxRegime).where(FundTaxRegime.user_id == user_id, FundTaxRegime.instrument_id == instrument_id)
    ).one_or_none()
    if payload.tax_regime == registry_regime(instrument):
        if row is not None:
            db.delete(row)
    else:
        row = row or FundTaxRegime(user_id=user_id, instrument_id=instrument_id, tax_regime=payload.tax_regime)
        row.tax_regime, row.updated_at = payload.tax_regime, utc_now()
        db.add(row)
    db.commit()


def fund_instrument(db: Session, entry: FundEntry) -> Instrument:
    instrument = upsert_instrument(db, FUND_MARKET, entry.key, "fund")
    _apply_entry(instrument, entry)
    db.add(instrument)
    return instrument


def find_entry(db: Session, data: FundData | None, key: str) -> FundEntry:
    """The registry's entry, or the copy kept on an instrument already used."""
    cnpj, subclass = parse_key(key)
    found = data.entry(cnpj, subclass) if data is not None else None
    if found is not None:
        return found
    instrument = db.exec(
        select(Instrument).where(Instrument.market == FUND_MARKET, Instrument.ticker == fund_key(cnpj, subclass))
    ).one_or_none()
    if instrument is not None:
        return entry_of(instrument)
    raise FundNotFound("Fundo não encontrado no cadastro da CVM. Escolha o fundo pela busca.")


def search_item(entry: FundEntry) -> FundSearchItem:
    return FundSearchItem(
        key=entry.key,
        cnpj=format_cnpj(entry.cnpj),
        subclass=entry.subclass,
        name=entry.short_name,
        full_name=entry.name,
        fund_name=entry.fund_name,
        classification=entry.classification,
        anbima_classification=entry.anbima_classification,
        status=entry.status,
        fund_type=entry.fund_type,
        active=entry.status == "Em Funcionamento Normal",
        pension=entry.pension,
        come_cotas=entry.come_cotas and entry.tax_regime != "equity",
    )


def held_funds(db: Session, user_id: int, pension: bool, query: str = "") -> list[FundSearchItem]:
    """Funds (or pension funds) the investor holds quotas of today, each with
    the plans that hold them (portfolio, platform and, in pension, PGBL or
    VGBL and table): what a redemption can come from. ``query`` narrows them
    by name or CNPJ, as the registry search does."""
    wanted = normalize(query)
    numbers = digits(query)
    held = []
    for instrument_id, movements in fund_instruments(db, user_id).items():
        instrument = db.get(Instrument, instrument_id)
        entry = entry_of(instrument)
        if entry.pension != pension:
            continue
        text = normalize(f"{entry.name} {entry.short_name} {entry.fund_name or ''}")
        if wanted and wanted not in text and not (numbers and numbers in entry.cnpj):
            continue
        lots = fund_ledger(db, instrument, movements).lots
        holdings = [
            FundHolding(portfolio_id=key[0], investment_account_id=key[1], pension_plan=key[2], tax_regime=key[3])
            for key, items in sorted(
                lots.items(), key=lambda pair: (pair[0][0], pair[0][1], pair[0][2] or "", pair[0][3] or "")
            )
            if any(lot.quantity > 0 for lot in items)
        ]
        if holdings:
            held.append(search_item(entry).model_copy(update={"holdings": holdings}))
    return sorted(held, key=lambda item: item.name)


def quotes_of(db: Session, instrument_id: int, through: date | None = None) -> dict[date, Decimal]:
    query = select(DailyPrice).where(DailyPrice.instrument_id == instrument_id)
    if through is not None:
        query = query.where(DailyPrice.trading_date <= through)
    return {row.trading_date: row.close for row in db.exec(query).all()}


def fund_ledger(
    db: Session, instrument: Instrument, movements: list[Movement], through: date | None = None, days=(), **checks
) -> FundLedger:
    entry = entry_of(instrument)
    product = product_of(instrument)
    # The movements are one investor's: their table.
    user_id = movements[0].user_id if movements else None
    return replay(
        movements,
        quotes_of(db, instrument.id),
        through or date.today(),
        product=product,
        come_cotas=entry.come_cotas,
        days=days,
        regime=regime_of(db, user_id, instrument),
        **checks,
    )


FUNDS = AssetClass(
    movement_types=FUND_MOVEMENTS,
    not_found=FundNotFound,
    conflict=FundConflict,
    ledger=fund_ledger,
    currency_message="Fundos e previdência usam uma plataforma em reais.",
    noun="movimentação",
)
user_movements = FUNDS.user_movements
fund_instruments = FUNDS.instruments
owns_fund = FUNDS.owns


@financial_precision()
def movement_response(movement: Movement, instrument: Instrument, regime: str | None = None) -> FundMovementResponse:
    amount = amount_of(movement)
    net = amount - movement.withholding_tax - movement.iof if movement.movement_type == "redemption" else amount
    return FundMovementResponse(
        id=movement.id,
        instrument_id=movement.instrument_id,
        portfolio_id=movement.portfolio_id,
        investment_account_id=movement.investment_account_id,
        product=product_of(instrument),
        fund_key=instrument.ticker,
        movement_type=movement.movement_type,
        movement_date=movement.movement_date,
        quantity=movement.quantity,
        quota=movement.unit_price,
        amount=amount,
        tax_regime=(regime or movement.tax_regime) if movement.movement_type == "subscription" else None,
        pension_plan=movement.pension_plan,
        withholding_tax=movement.withholding_tax,
        iof=movement.iof,
        net_amount=net,
        version=movement.version,
        created_at=movement.created_at,
    )


def _check_product(entry: FundEntry, payload: FundMovementInput) -> None:
    if payload.product == "fund" and entry.pension:
        raise ValueError("Este fundo é de previdência. Registre a movimentação em Previdência.")
    if payload.product == "pension" and not entry.pension:
        raise ValueError("Este fundo não é de previdência. Registre a movimentação em Fundos de investimento.")
    if payload.product == "pension" and payload.pension_plan is None:
        raise ValueError("Informe o plano: PGBL ou VGBL.")
    # A fund's table comes from its registry (``regime_of``): only a plan's is
    # chosen, and a redemption names it to leave that plan only.
    if payload.product == "pension" and payload.tax_regime not in PENSION_REGIMES:
        raise ValueError("Informe a tabela de imposto da previdência: regressiva ou progressiva.")


def _quantity(
    db: Session, user_id: int, instrument: Instrument, payload: FundMovementInput, exclude_id: int | None = None
) -> Decimal:
    if payload.redeem_all:
        movements = [
            m
            for m in user_movements(db, user_id, instrument.id)
            if m.id != exclude_id and m.movement_date <= payload.movement_date
        ]
        state = fund_ledger(db, instrument, movements, payload.movement_date - timedelta(days=1))
        # Same-day movements (an application) count; that day's come-cotas comes after.
        same_day = [m for m in movements if m.movement_date == payload.movement_date]
        for movement in same_day:
            if movement.movement_type == "subscription":
                ledger_module._subscribe(state, movement, product_of(instrument), regime_of(db, user_id, instrument))
            else:
                ledger_module._redeem(state, movement, product_of(instrument))
        pension = payload.product == "pension"
        held = ledger_module.available(
            state,
            payload.portfolio_id,
            payload.investment_account_id,
            payload.pension_plan if pension else None,
            payload.tax_regime if pension else None,
        )
        if held <= 0:
            raise ValueError(f"Não havia cotas para resgatar nesta plataforma em {payload.movement_date:%d/%m/%Y}.")
        # Twelve places, down: what is left (under 10⁻¹²) goes with the redemption.
        return held.quantize(QUANTITY_PLACES, rounding=ROUND_DOWN).normalize()
    if payload.quantity is not None:
        return payload.quantity
    assert payload.amount is not None
    with localcontext() as ctx:
        ctx.prec = 50
        return (payload.amount / payload.quota).quantize(QUANTITY_PLACES, rounding=ROUND_HALF_EVEN).normalize()


def _values(
    db: Session, user_id: int, instrument: Instrument, payload: FundMovementInput, exclude_id: int | None = None
) -> dict:
    redemption = payload.movement_type == "redemption"
    return {
        "instrument_id": instrument.id,
        "portfolio_id": payload.portfolio_id,
        "investment_account_id": payload.investment_account_id,
        "movement_date": payload.movement_date,
        "movement_type": payload.movement_type,
        "quantity": _quantity(db, user_id, instrument, payload, exclude_id),
        "unit_price": payload.quota,
        "fees": ZERO,
        # A pension redemption keeps its plan's table; a fund's comes from the registry.
        "tax_regime": (payload.tax_regime if payload.product == "pension" else None)
        if redemption
        else regime_of(db, user_id, instrument) or payload.tax_regime,
        "pension_plan": payload.pension_plan if payload.product == "pension" else None,
        "withholding_tax": payload.withholding_tax if redemption else ZERO,
        "iof": payload.iof if redemption and payload.product == "fund" else ZERO,
        "market_check": "ok",
        "market_check_note": None,
    }


def _resolver(db: Session, user_id: int, payload: FundMovementInput, data: FundData | None):
    """The fund's instrument and the movement's values, for ``FUNDS``."""

    def resolve(exclude_id: int | None) -> tuple[Instrument, dict]:
        entry = find_entry(db, data, payload.fund_key)
        _check_product(entry, payload)
        instrument = fund_instrument(db, entry)
        db.flush()
        return instrument, _values(db, user_id, instrument, payload, exclude_id)

    return resolve


@financial_precision()
def create_fund_movement(
    db: Session, user_id: int, payload: CreateFundMovementRequest, data: FundData | None
) -> tuple[FundMovementResponse, bool]:
    return FUNDS.create(db, user_id, payload, _resolver(db, user_id, payload, data), movement_response)


@financial_precision()
def correct_fund_movement(
    db: Session, user_id: int, movement_id: int, version: int, payload: FundMovementInput | None, data: FundData | None
) -> FundMovementResponse | None:
    """Edit (with a payload) or delete a movement; the history must still add up."""
    resolve = _resolver(db, user_id, payload, data) if payload is not None else None
    return FUNDS.correct(db, user_id, movement_id, version, payload, resolve, movement_response)


def fund_quote(db: Session, data: FundData | None, key: str, day: date, *, download: bool) -> FundQuoteResponse:
    """The quota of a day (or the last one before it) for the form. A FIP's
    is its last report's, dated by the report: the stored series repeats it
    on every day."""
    cnpj, subclass = parse_key(key)
    code = fund_key(cnpj, subclass)
    instrument = db.exec(
        select(Instrument).where(Instrument.market == FUND_MARKET, Instrument.ticker == code)
    ).one_or_none()
    fip = (
        entry_of(instrument).fund_type == FIP_TYPE
        if instrument is not None
        else data is not None and data.is_fip(cnpj, subclass)
    )
    found = None
    if fip and data is not None and data.fip is not None:
        found = data.fip.quote_on(cnpj, subclass, day, download=download)
    if found is None and instrument is not None:
        # A FIP's quotas typed before its first report value the position,
        # but are not CVM's: never suggested as such.
        query = select(DailyPrice).where(
            DailyPrice.instrument_id == instrument.id,
            DailyPrice.trading_date <= day,
            DailyPrice.source != FIP_MOVEMENT_SOURCE,
        )
        if not fip:
            query = query.where(DailyPrice.trading_date >= day - timedelta(days=7))
        row = db.exec(query.order_by(DailyPrice.trading_date.desc()).limit(1)).first()
        if row is not None:
            found = (row.trading_date, row.close)
    if found is None and data is not None and not fip:
        try:
            found = data.quote_on(cnpj, subclass, day, download=download)
        except FundDataUnavailable:
            found = None
    if found is None:
        raise FundNotFound(f"A CVM ainda não tem a cota deste fundo em {day:%d/%m/%Y}. Informe a cota do extrato.")
    quote_date, quota = found
    return FundQuoteResponse(
        key=code, quote_date=quote_date, quota=quota, suggested_quota=format(quota.normalize(), "f")
    )


def fund_last_quote(
    db: Session, data: FundData | None, key: str, *, download: bool, today: date | None = None
) -> FundQuoteResponse:
    """The fund's last quota, however old: the last day the form can take.
    The stored history first (a fund that stopped reporting years ago is
    answered without reading CVM's files); the recent files, already cached,
    may have a newer one than the last sync."""
    today = today or date.today()
    cnpj, subclass = parse_key(key)
    code = fund_key(cnpj, subclass)
    instrument = db.exec(
        select(Instrument).where(Instrument.market == FUND_MARKET, Instrument.ticker == code)
    ).one_or_none()
    found = None
    if instrument is not None:
        row = db.exec(
            select(DailyPrice)
            .where(DailyPrice.instrument_id == instrument.id, DailyPrice.trading_date <= today)
            .order_by(DailyPrice.trading_date.desc())
            .limit(1)
        ).first()
        if row is not None:
            found = (row.trading_date, row.close)
    if data is not None:
        try:
            recent = data.quote_on(cnpj, subclass, today, download=download and found is None)
        except FundDataUnavailable:
            recent = None
        if recent is not None and (found is None or recent[0] > found[0]):
            found = recent
    if found is None:
        raise FundNotFound("A CVM não tem cotas recentes deste fundo. Informe a cota do extrato.")
    quote_date, quota = found
    return FundQuoteResponse(
        key=code, quote_date=quote_date, quota=quota, suggested_quota=format(quota.normalize(), "f")
    )


@financial_precision()
def fund_available(
    db: Session,
    user_id: int,
    key: str,
    portfolio_id: int,
    account_id: int,
    plan: str | None,
    day: date,
    regime: str | None = None,
    quota: Decimal | None = None,
    amount: Decimal | None = None,
    redeem_all: bool = False,
    exclude_id: int | None = None,
) -> FundAvailableResponse:
    """Quotas of a plan on ``day`` and, with the redemption's quota and amount
    (or ``redeem_all``), the income tax and IOF it would withhold."""
    cnpj, subclass = parse_key(key)
    instrument = db.exec(
        select(Instrument).where(Instrument.market == FUND_MARKET, Instrument.ticker == fund_key(cnpj, subclass))
    ).one_or_none()
    if instrument is None:
        return FundAvailableResponse(quantity=ZERO)
    product = product_of(instrument)
    plan_args = (
        portfolio_id,
        account_id,
        plan if product == "pension" else None,
        regime if product == "pension" else None,
    )
    movements = [m for m in user_movements(db, user_id, instrument.id) if m.movement_date <= day and m.id != exclude_id]
    state = fund_ledger(db, instrument, movements, day)
    held = ledger_module.available(state, *plan_args)
    quotes = quotes_of(db, instrument.id, day)
    last = max(quotes) if quotes else None
    last_quota = quotes[last] if last else None
    tax = iof = None
    if quota is not None and (redeem_all or amount is not None):
        wanted = held if redeem_all else min(amount / quota, held)
        tax, iof = ledger_module.redemption_estimate(state, *plan_args, wanted, quota, day, product)
        tax, iof = tax.quantize(Decimal("0.01")), iof.quantize(Decimal("0.01"))
    return tidy(
        FundAvailableResponse(
            quantity=held,
            quota=last_quota,
            quote_date=last,
            value=held * last_quota if last_quota else None,
            tax=tax,
            iof=iof,
        )
    )


def _latest(quotes: dict[date, Decimal], today: date) -> tuple[date | None, Decimal | None, Decimal | None]:
    """The last quota up to today and the one before it."""
    days = sorted(day for day in quotes if day <= today)
    if not days:
        return None, None, None
    previous = quotes[days[-2]] if len(days) > 1 else None
    return days[-1], quotes[days[-1]], previous


@financial_precision()
def fund_position(
    db: Session, instrument: Instrument, movements: list[Movement], today: date | None = None
) -> PositionResponse | None:
    today = today or date.today()
    if not movements:
        return None
    state = fund_ledger(db, instrument, movements, today)
    quantity, cost = state.quantity, state.cost
    if quantity <= 0:
        return None
    quotes = quotes_of(db, instrument.id, today)
    quote_date, quota, previous = _latest(quotes, today)
    sync = sync_state(db, instrument.id)
    entry = entry_of(instrument)
    if quota is None and (sync.status in ("pending", "syncing") or entry.fund_type == FIP_TYPE):
        # A fund just registered: until CVM's quotas arrive, the quota of its
        # last movement, the one on the form. A FIP bought before its first
        # report has only that one.
        last = max(movements, key=lambda m: (m.movement_date, m.id))
        quote_date, quota = last.movement_date, last.unit_price
    value = quantity * quota if quota is not None else None
    change = quota - previous if quota is not None and previous else None
    return tidy(
        PositionResponse(
            opened_on=min(m.movement_date for m in movements),
            instrument_id=instrument.id,
            ticker=entry.short_name,
            market=instrument.market,
            quantity=quantity,
            acquisition_cost=cost,
            last_close=quota,
            last_trading_date=quote_date,
            market_value=value,
            currency="BRL",
            sync=sync,
            # Before income tax: come-cotas withheld counts back, as in the fund's quota.
            economic_result=state.realized + value - cost + state.withheld if value is not None else None,
            realized_result=state.realized,
            net_purchases=state.purchases,
            daily_change=change,
            daily_change_percentage=change / previous if change is not None else None,
            daily_change_date=quote_date if change is not None else None,
            asset_class="fund",
            product=product_of(instrument),
            name=entry.name,
        )
    )


def fund_positions(
    db: Session,
    user_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    instrument_id: int | None = None,
) -> list[PositionResponse]:
    return FUNDS.positions(
        db,
        user_id,
        lambda instrument, movements: fund_position(db, instrument, movements),
        portfolio_id,
        investment_account_id,
        instrument_id,
    )


@financial_precision()
def fund_closed_positions(db: Session, user_id: int, portfolio_id: int | None = None) -> list[ClosedPositionResponse]:
    closed = []
    for instrument_id, movements in fund_instruments(db, user_id, portfolio_id).items():
        instrument = db.get(Instrument, instrument_id)
        state = fund_ledger(db, instrument, movements)
        if state.quantity > 0 or not state.redemptions:
            continue
        entry = entry_of(instrument)
        # Closed, the result is after the taxes withheld: income tax and IOF
        # at the redemptions and the come-cotas taken from the quotas. No
        # average price: a quota's is not how anyone reads a fund.
        taxes = state.come_cotas_paid + sum(
            (m.withholding_tax + m.iof for m in movements if m.movement_type == "redemption"), ZERO
        )
        closed.append(
            ClosedPositionResponse(
                instrument_id=instrument_id,
                ticker=entry.short_name,
                currency="BRL",
                opened_on=min(m.movement_date for m in movements),
                closed_on=max(m.movement_date for m in movements),
                purchases=state.purchases,
                sales=state.sales,
                average_purchase_price=None,
                average_sale_price=None,
                distributions=ZERO,
                result=state.realized - taxes,
                taxes=taxes,
                asset_class="fund",
                product=product_of(instrument),
                name=entry.name,
            )
        )
    return tidy(closed)


__all__ = [
    "FundConflict",
    "FundLedgerError",
    "FundNotFound",
    "create_fund_movement",
    "correct_fund_movement",
    "fund_available",
    "fund_closed_positions",
    "held_funds",
    "fund_positions",
    "fund_quote",
    "is_fund",
    "owns_fund",
    "redemption_terms_of",
    "search_item",
    "set_redemption_terms",
    "clear_redemption_terms",
    "set_tax_regime",
    "short_name",
]
