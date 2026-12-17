"""Corporate debt: the registry entry, movements and positions of debentures,
CRI and CRA. The details page is in ``details`` and the sync in ``sync``.

An instrument of market ``SND`` is a debenture (code ``IPIPA6``); of market
``CETIP``, a CRI or CRA (code ``CRA019003V2``). The registry's description
and the payments are copied to the instrument's metadata when a movement is
registered and on each sync, so positions never depend on the files being
downloaded. A debenture's mark of each day goes to ``daily_prices``: its PU
on the SND's curve (the issue's), with ANBIMA's indicative price in
``raw_data``, kept and not used. A debenture is valued on the curve of each
purchase (``ledger.Pricing``). A CRI or CRA is valued by the value per certificate of CVM's monthly
reports.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

from sqlmodel import Session, select

from ..core.asset_movements import AssetClass, metadata_of, sync_state, tidy, upsert_instrument
from ..core.decimals import financial_precision
from ..models import (
    CORPORATE_MOVEMENTS,
    DEBENTURE_MARKET,
    SECURITIZED_MARKET,
    DailyPrice,
    Instrument,
    Movement,
    utc_now,
)
from ..schemas import (
    ClosedPositionResponse,
    CorporateAvailableResponse,
    CorporateHolding,
    CorporateMovementInput,
    CorporateMovementResponse,
    CorporateQuoteResponse,
    CorporateSearchItem,
    CreateCorporateMovementRequest,
    PositionResponse,
    SyncStateResponse,
)
from ..sources.corporate_data import (
    CorporateData,
    CorporateDataUnavailable,
    DebentureEntry,
    DebtEvent,
    SecuritizedEntry,
    SecuritizedMonth,
    parse_rate,
    rate_label,
)
from . import ledger as ledger_module
from .ledger import (
    AMORTIZE,
    BUY,
    INTEREST,
    SELL,
    CorporateLedger,
    CorporateLedgerError,
    Pricing,
    ScheduledEvent,
    replay,
    sale_estimate,
)

logger = logging.getLogger(__name__)
ZERO = Decimal("0")
SOURCE = "snd_anbima"
CENTS = Decimal("0.01")
QUANTITY_PLACES = Decimal("1e-8")
TYPES = {"purchase": BUY, "sale": SELL, "interest": INTEREST, "amortization": AMORTIZE}
NAMES = {value: key for key, value in TYPES.items()}
MARKETS = {"debenture": DEBENTURE_MARKET, "securitized": SECURITIZED_MARKET}
ASSET_CLASSES = {"debenture": "corporate_bond", "securitized": "securitized_credit"}


class CorporateNotFound(LookupError):
    pass


class CorporateConflict(Exception):
    pass


def kind_of(instrument: Instrument | None) -> str | None:
    if instrument is None:
        return None
    return {DEBENTURE_MARKET: "debenture", SECURITIZED_MARKET: "securitized"}.get(instrument.market)


def is_corporate(instrument: Instrument | None) -> bool:
    return kind_of(instrument) is not None


def debenture_of(instrument: Instrument) -> DebentureEntry:
    data = metadata_of(instrument).get("debenture")
    if not data:
        raise CorporateNotFound("Debênture sem cadastro.")
    return DebentureEntry.from_metadata(data)


def securitized_of(instrument: Instrument) -> SecuritizedEntry:
    data = metadata_of(instrument).get("securitized")
    if not data:
        raise CorporateNotFound("Certificado sem cadastro.")
    return SecuritizedEntry.from_metadata(data)


def terms_of(instrument: Instrument) -> tuple[str, Decimal] | None:
    """A CRI or CRA's indexer and rate for the curve."""
    data = metadata_of(instrument).get("terms")
    return (data["indexer"], Decimal(data["rate"])) if data else None


def events_of(instrument: Instrument) -> list[DebtEvent]:
    return [DebtEvent.from_metadata(item) for item in metadata_of(instrument).get("events") or []]


def months_of(instrument: Instrument) -> list[SecuritizedMonth]:
    return [SecuritizedMonth.from_metadata(item) for item in metadata_of(instrument).get("months") or []]


def exempt_of(instrument: Instrument) -> bool:
    """Incentivized debentures (Lei 12.431), CRI and CRA: no income tax for individuals."""
    return kind_of(instrument) == "securitized" or debenture_of(instrument).incentivized


def name_of(instrument: Instrument) -> str:
    return debenture_of(instrument).name if kind_of(instrument) == "debenture" else securitized_of(instrument).name


def _save(instrument: Instrument, **values) -> None:
    instrument.metadata_json = json.dumps(metadata_of(instrument) | values, ensure_ascii=False, sort_keys=True)


def debenture_instrument(db: Session, entry: DebentureEntry) -> Instrument:
    instrument = upsert_instrument(db, DEBENTURE_MARKET, entry.code, "corporate_bond")
    instrument.asset_class, instrument.instrument_type = "corporate_bond", "DEB"
    instrument.classification_source, instrument.classification_updated_at = "snd", utc_now()
    instrument.name, instrument.isin = entry.name, entry.isin
    _save(instrument, debenture=entry.as_metadata())
    db.add(instrument)
    return instrument


def securitized_instrument(
    db: Session, entry: SecuritizedEntry, months: list[SecuritizedMonth] | None, terms: tuple[str, Decimal] | None
) -> Instrument:
    instrument = upsert_instrument(db, SECURITIZED_MARKET, entry.code, "securitized_credit")
    instrument.asset_class, instrument.instrument_type = "securitized_credit", entry.kind
    instrument.classification_source, instrument.classification_updated_at = "cvm", utc_now()
    instrument.name, instrument.isin = entry.name, entry.isin
    values: dict = {"securitized": entry.as_metadata()}
    if months is not None:
        values["months"] = [month.as_metadata() for month in months]
    if terms is not None:
        values["terms"] = {"indexer": terms[0], "rate": str(terms[1])}
    _save(instrument, **values)
    db.add(instrument)
    return instrument


def _by_code(db: Session, kind: str, code: str) -> Instrument | None:
    return db.exec(
        select(Instrument).where(Instrument.market == MARKETS[kind], Instrument.ticker == code.strip().upper())
    ).one_or_none()


# Search ------------------------------------------------------------------------


def debenture_item(entry: DebentureEntry, instrument_id: int | None = None) -> CorporateSearchItem:
    return CorporateSearchItem(
        kind="debenture",
        product="DEB",
        code=entry.code,
        name=entry.name,
        issuer=entry.issuer,
        isin=entry.isin,
        maturity=entry.maturity,
        rate_label=entry.rate_label,
        situation=entry.situation,
        exempt=entry.incentivized,
        instrument_id=instrument_id,
    )


def securitized_item(
    entry: SecuritizedEntry, terms: tuple[str, Decimal] | None = None, instrument_id: int | None = None
) -> CorporateSearchItem:
    parsed = terms or parse_rate(entry.rate_text)
    return CorporateSearchItem(
        kind="securitized",
        product=entry.kind,
        code=entry.code,
        name=entry.name,
        issuer=entry.issuer,
        isin=entry.isin,
        maturity=entry.maturity,
        rate_label=curve_label(parsed) if parsed else entry.rate_text,
        situation=entry.situation,
        exempt=True,
        indexer=parsed[0] if parsed else None,
        rate=parsed[1] if parsed else None,
        instrument_id=instrument_id,
    )


def curve_label(terms: tuple[str, Decimal]) -> str:
    indexer, rate = terms
    if indexer == "cdi":
        return rate_label("DI", rate, None)
    if indexer == "cdi_spread":
        return rate_label("DI", Decimal(100), rate)
    if indexer == "ipca":
        return rate_label("IPCA", None, rate)
    return rate_label("PRE", None, rate)


def item_of(instrument: Instrument, holdings: list[CorporateHolding] | None = None) -> CorporateSearchItem:
    if kind_of(instrument) == "debenture":
        item = debenture_item(debenture_of(instrument), instrument.id)
    else:
        item = securitized_item(securitized_of(instrument), terms_of(instrument), instrument.id)
    return item.model_copy(update={"holdings": holdings or []})


def held_titles(db: Session, user_id: int, kind: str) -> list[CorporateSearchItem]:
    """Titles held today, each with the portfolios and platforms that hold them."""
    result = []
    for instrument_id, movements in corporate_instruments(db, user_id, kind=kind).items():
        instrument = db.get(Instrument, instrument_id)
        state = corporate_ledger(db, instrument, movements)
        holdings = [
            CorporateHolding(portfolio_id=key[0], investment_account_id=key[1])
            for key, lots in sorted(state.lots.items())
            if any(lot.quantity > 0 for lot in lots)
        ]
        if holdings:
            result.append(item_of(instrument, holdings))
    return sorted(result, key=lambda item: item.code)


# Movements ---------------------------------------------------------------------


def corporate_instruments(
    db: Session,
    user_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    kind: str | None = None,
) -> dict[int, list[Movement]]:
    market = MARKETS[kind] if kind is not None else None
    return CORPORATE.instruments(db, user_id, portfolio_id, investment_account_id, market)


def marks_of(db: Session, instrument_id: int, through: date | None = None) -> dict[date, Decimal]:
    """A debenture's PU on the SND's curve (the issue's), by day."""
    query = select(DailyPrice.trading_date, DailyPrice.raw_data).where(DailyPrice.instrument_id == instrument_id)
    if through is not None:
        query = query.where(DailyPrice.trading_date <= through)
    curve: dict[date, Decimal] = {}
    for day, raw in db.exec(query).all():
        extra = json.loads(raw or "{}")
        if extra.get("curve"):
            curve[day] = Decimal(extra["curve"])
    return curve


def _scheduled(instrument: Instrument) -> list[ScheduledEvent]:
    if kind_of(instrument) == "debenture":
        return [ScheduledEvent(event, event.day) for event in events_of(instrument)]
    result = []
    for month in months_of(instrument):
        # The report says the month, not the day: paid on its last day, to
        # whoever held the certificate when the month began.
        end = month_end(month.month)
        for kind, amount in (("interest", month.unit_interest), ("amortization", month.unit_amortization)):
            if amount > 0:
                label = "Juros" if kind == "interest" else "Amortização"
                result.append(ScheduledEvent(DebtEvent(end, kind, label, amount, True, "cvm"), month.month))
    return result


def month_end(month: date) -> date:
    return (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def pricing_of(db: Session, instrument: Instrument, first: date, through: date) -> Pricing:
    if kind_of(instrument) == "debenture":
        curve = marks_of(db, instrument.id, through)
        maturity = debenture_of(instrument).maturity if metadata_of(instrument).get("debenture") else None
        return Pricing(marks=curve, curve=curve, maturity=maturity, purchase_curve=True)
    # CRI and CRA: the value per certificate of each month's report, on the
    # month's last day. Securitizers often pay without reporting the payment
    # and report the new value with it: their own value beats a curve.
    marks = {
        month_end(month.month): month.unit_value
        for month in months_of(instrument)
        if month.unit_value and month_end(month.month) <= through
    }
    return Pricing(marks=marks, curve=marks)


def corporate_ledger(
    db: Session, instrument: Instrument, movements: list[Movement], through: date | None = None, days=(), **checks
) -> CorporateLedger:
    through = through or date.today()
    first = min((m.movement_date for m in movements), default=through)
    maturity = securitized_of(instrument).maturity if kind_of(instrument) == "securitized" else None
    return replay(
        movements,
        _scheduled(instrument),
        pricing_of(db, instrument, first, through),
        exempt_of(instrument),
        through,
        maturity=maturity,
        days=days,
        **checks,
    )


CORPORATE = AssetClass(
    movement_types=CORPORATE_MOVEMENTS,
    not_found=CorporateNotFound,
    conflict=CorporateConflict,
    ledger=corporate_ledger,
    currency_message="Dívida corporativa usa uma plataforma em reais.",
)
user_movements = CORPORATE.user_movements
owns_corporate = CORPORATE.owns


@financial_precision()
def movement_response(movement: Movement, instrument: Instrument) -> CorporateMovementResponse:
    amount = (movement.quantity * movement.unit_price).quantize(CENTS)
    kind = NAMES[movement.movement_type]
    net = (
        amount + movement.fees
        if kind == "purchase"
        else amount - movement.fees - movement.withholding_tax - movement.iof
    )
    return CorporateMovementResponse(
        id=movement.id,
        instrument_id=movement.instrument_id,
        portfolio_id=movement.portfolio_id,
        investment_account_id=movement.investment_account_id,
        code=instrument.ticker,
        kind=kind_of(instrument),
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


def _target(db: Session, data: CorporateData | None, payload: CorporateMovementInput) -> Instrument:
    """The title's instrument, with the registry's description copied to it."""
    code = payload.code.strip().upper()
    if payload.kind == "debenture":
        entry = data.debenture(code) if data is not None else None
        if entry is None:
            known = _by_code(db, "debenture", code)
            if known is None:
                raise CorporateNotFound("Debênture não encontrada. Escolha a debênture pela busca.")
            return known
        return debenture_instrument(db, entry)
    found = data.securitized(code) if data is not None else None
    known = _by_code(db, "securitized", code)
    typed = (payload.indexer, payload.rate) if payload.indexer and payload.rate is not None else None
    if found is None:
        if known is None:
            raise CorporateNotFound("Certificado não encontrado. Escolha o CRI ou CRA pela busca.")
        if typed is not None:
            _save(known, terms={"indexer": typed[0], "rate": str(typed[1])})
        return known
    entry, months = found
    # The rate is shown, not used: the value comes from the reports.
    terms = typed or (terms_of(known) if known is not None else None) or parse_rate(entry.rate_text)
    return securitized_instrument(db, entry, months, terms)


def _check_dates(instrument: Instrument, payload: CorporateMovementInput) -> None:
    if payload.kind != kind_of(instrument):
        raise CorporateNotFound("Título não encontrado.")
    if payload.kind == "debenture":
        entry = debenture_of(instrument)
        if entry.issued_on and payload.movement_type == "purchase" and payload.movement_date < entry.issued_on:
            raise ValueError(f"A debênture foi emitida em {entry.issued_on:%d/%m/%Y}.")
        maturity = entry.maturity
    else:
        maturity = securitized_of(instrument).maturity
    if maturity and payload.movement_type in ("purchase", "sale") and payload.movement_date >= maturity:
        raise ValueError(f"O título vence em {maturity:%d/%m/%Y}: a operação tem de ser antes disso.")


def _quantity(
    db: Session, user_id: int, instrument: Instrument, payload: CorporateMovementInput, exclude_id: int | None = None
) -> Decimal:
    if payload.sell_all:
        movements = [
            m
            for m in user_movements(db, user_id, instrument.id)
            if m.id != exclude_id and m.movement_date <= payload.movement_date
        ]
        state = corporate_ledger(db, instrument, movements, payload.movement_date)
        held = ledger_module.available(state, payload.portfolio_id, payload.investment_account_id)
        if held <= 0:
            raise ValueError(f"Não havia títulos para vender nesta plataforma em {payload.movement_date:%d/%m/%Y}.")
        return held.quantize(QUANTITY_PLACES, rounding=ROUND_DOWN).normalize()
    assert payload.quantity is not None
    return payload.quantity


def _values(
    db: Session, user_id: int, instrument: Instrument, payload: CorporateMovementInput, exclude_id: int | None = None
) -> dict:
    kind = payload.movement_type
    quantity = _quantity(db, user_id, instrument, payload, exclude_id)
    return {
        "instrument_id": instrument.id,
        "portfolio_id": payload.portfolio_id,
        "investment_account_id": payload.investment_account_id,
        "movement_date": payload.movement_date,
        "movement_type": TYPES[kind],
        "quantity": quantity,
        "unit_price": payload.unit_price,
        "fees": payload.fees if kind in ("purchase", "sale") else ZERO,
        "withholding_tax": payload.withholding_tax if kind != "purchase" else ZERO,
        "iof": payload.iof if kind == "sale" else ZERO,
        "tax_regime": None,
        "pension_plan": None,
        "market_check": "ok",
        "market_check_note": None,
    }


def _resolver(db: Session, user_id: int, payload: CorporateMovementInput, data: CorporateData | None):
    """The title's instrument (with the registry's description) and the movement's values, for ``CORPORATE``."""

    def resolve(exclude_id: int | None) -> tuple[Instrument, dict]:
        instrument = _target(db, data, payload)
        db.flush()
        _check_dates(instrument, payload)
        return instrument, _values(db, user_id, instrument, payload, exclude_id)

    return resolve


@financial_precision()
def create_corporate_movement(
    db: Session, user_id: int, payload: CreateCorporateMovementRequest, data: CorporateData | None
) -> tuple[CorporateMovementResponse, bool]:
    return CORPORATE.create(db, user_id, payload, _resolver(db, user_id, payload, data), movement_response)


@financial_precision()
def correct_corporate_movement(
    db: Session,
    user_id: int,
    movement_id: int,
    version: int,
    payload: CorporateMovementInput | None,
    data: CorporateData | None,
) -> CorporateMovementResponse | None:
    """Edit (with a payload) or delete a movement; the history must still add up."""
    resolve = _resolver(db, user_id, payload, data) if payload is not None else None
    return CORPORATE.correct(db, user_id, movement_id, version, payload, resolve, movement_response)


# Quotes and estimates -------------------------------------------------------------


def corporate_quote(db: Session, data: CorporateData | None, kind: str, code: str, day: date) -> CorporateQuoteResponse:
    """The price of a day (or the last one within a week) for the form."""
    code = code.strip().upper()
    if kind == "debenture":
        instrument = _by_code(db, "debenture", code)
        if instrument is not None:
            curve = marks_of(db, instrument.id, day)
            recent = [d for d in curve if day - timedelta(days=7) <= d <= day]
            if recent:
                last = max(recent)
                return _quote(code, last, curve[last], "curve")
        if data is not None:
            try:
                prices = data.curve_prices(code, day - timedelta(days=7), day)
            except Exception as error:  # noqa: BLE001 - the SND may be down: the investor types the price.
                logger.warning("PU do SND indisponível para %s: %s", code, error)
                prices = []
            if prices:
                return _quote(code, prices[-1].day, prices[-1].price, "curve")
        raise CorporateNotFound(f"Sem preço desta debênture em {day:%d/%m/%Y}. Informe o preço da nota.")
    found = data.securitized(code) if data is not None else None
    months = found[1] if found else []
    month = next((m for m in reversed(months) if m.month <= day and m.unit_value), None)
    if month is None:
        raise CorporateNotFound("Sem valor deste certificado. Informe o preço da nota.")
    return _quote(code, month.month, month.unit_value, "cvm")


def _quote(code: str, day: date, price: Decimal, source: str) -> CorporateQuoteResponse:
    return CorporateQuoteResponse(
        code=code,
        quote_date=day,
        price=price,
        source=source,
        suggested_price=format(price.quantize(Decimal("1e-6")).normalize(), "f"),
    )


@financial_precision()
def corporate_available(
    db: Session,
    user_id: int,
    kind: str,
    code: str,
    portfolio_id: int,
    account_id: int,
    day: date,
    price: Decimal | None = None,
    quantity: Decimal | None = None,
    sell_all: bool = False,
    exclude_id: int | None = None,
) -> CorporateAvailableResponse:
    instrument = _by_code(db, kind, code)
    if instrument is None:
        return CorporateAvailableResponse(quantity=ZERO)
    movements = [m for m in user_movements(db, user_id, instrument.id) if m.movement_date <= day and m.id != exclude_id]
    state = corporate_ledger(db, instrument, movements, day)
    held = ledger_module.available(state, portfolio_id, account_id)
    pricing = pricing_of(db, instrument, movements[0].movement_date if movements else day, day)
    lots = ledger_module.scope_lots(state, portfolio_id, account_id)
    value = sum((lot.quantity * pricing.unit_value(lot, day) for lot in lots), ZERO)
    tax = iof = None
    if price is not None and (sell_all or quantity is not None):
        wanted = held if sell_all else min(quantity, held)
        tax, iof = (
            part.quantize(CENTS)
            for part in sale_estimate(state, exempt_of(instrument), portfolio_id, account_id, wanted, price, day)
        )
    return CorporateAvailableResponse(
        quantity=held.normalize(),
        price=value / held if held else None,
        value=value.quantize(CENTS),
        tax=tax,
        iof=iof,
        closed_on=state.closed_on,
    )


# Positions -------------------------------------------------------------------------


def _sync_state(db: Session, instrument: Instrument) -> SyncStateResponse:
    """CRI and CRA have nothing to fetch: always ready."""
    if kind_of(instrument) == "securitized":
        return SyncStateResponse(status="ready")
    return sync_state(db, instrument.id)


def _value_day(instrument: Instrument, pricing: Pricing, today: date) -> tuple[date | None, date | None]:
    """The day of the last mark and of the one before it."""
    if pricing.own_curve:
        return today, today - timedelta(days=1)
    days = sorted(day for day in pricing.marks if day <= today)
    return (days[-1] if days else None), (days[-2] if len(days) > 1 else None)


@financial_precision()
def corporate_position(
    db: Session, instrument: Instrument, movements: list[Movement], today: date | None = None
) -> PositionResponse | None:
    today = today or date.today()
    if not movements:
        return None
    first = movements[0].movement_date
    pricing = pricing_of(db, instrument, first, today)
    last, previous = _value_day(instrument, pricing, today)
    if last is not None and last < first:
        last = None  # Only a report from before the purchase: the price paid stands.
    state = replay(
        movements,
        _scheduled(instrument),
        pricing,
        exempt_of(instrument),
        today,
        maturity=securitized_of(instrument).maturity if kind_of(instrument) == "securitized" else None,
        days=[d for d in (previous, today) if d is not None],
    )
    quantity, cost = state.quantity, state.cost
    if quantity <= 0:
        return None
    value = state.value(pricing, today)
    before = state.snapshots.get(previous) if previous else None
    change = value - before.value if before is not None and before.value > 0 and before.quantity == quantity else None
    # Bought today, or the quantity changed since the previous mark.
    moved = first == today or (previous is not None and (before is None or before.quantity != quantity))
    kind = kind_of(instrument)
    return tidy(
        PositionResponse(
            opened_on=first,
            instrument_id=instrument.id,
            ticker=name_of(instrument),
            market=instrument.market,
            quantity=quantity.normalize(),
            acquisition_cost=cost,
            last_close=value / quantity,
            last_trading_date=last,
            market_value=value,
            currency="BRL",
            sync=_sync_state(db, instrument),
            economic_result=state.realized + value - cost,
            realized_result=state.realized,
            net_purchases=state.purchases,
            distributions_accounted=state.income,
            daily_change=change,
            daily_change_percentage=change / before.value if change is not None else None,
            daily_change_date=last if change is not None else None,
            daily_change_applies=change is not None or not moved,
            asset_class=ASSET_CLASSES[kind],
            product=instrument.instrument_type,
            name=name_of(instrument),
        )
    )


def corporate_positions(
    db: Session,
    user_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    instrument_id: int | None = None,
) -> list[PositionResponse]:
    return CORPORATE.positions(
        db,
        user_id,
        lambda instrument, movements: corporate_position(db, instrument, movements),
        portfolio_id,
        investment_account_id,
        instrument_id,
    )


@financial_precision()
def corporate_closed_positions(
    db: Session, user_id: int, portfolio_id: int | None = None
) -> list[ClosedPositionResponse]:
    closed = []
    for instrument_id, movements in corporate_instruments(db, user_id, portfolio_id).items():
        instrument = db.get(Instrument, instrument_id)
        state = corporate_ledger(db, instrument, movements)
        if state.quantity > 0 or not (state.sales or state.closed_on):
            continue
        trades = [m for m in movements if m.movement_type in (BUY, SELL)]
        closed.append(
            ClosedPositionResponse(
                instrument_id=instrument_id,
                ticker=name_of(instrument),
                currency="BRL",
                opened_on=min(m.movement_date for m in trades),
                closed_on=max([m.movement_date for m in trades] + ([state.closed_on] if state.closed_on else [])),
                purchases=state.purchases,
                sales=state.proceeds,
                average_purchase_price=None,
                average_sale_price=None,
                distributions=state.income,
                result=state.realized - state.taxes,
                taxes=state.taxes,
                asset_class=ASSET_CLASSES[kind_of(instrument)],
                product=instrument.instrument_type,
                name=name_of(instrument),
            )
        )
    return tidy(closed)


# Details -----------------------------------------------------------------------------


# Sync ----------------------------------------------------------------------------------


__all__ = [
    "CorporateConflict",
    "CorporateLedgerError",
    "CorporateNotFound",
    "corporate_available",
    "corporate_closed_positions",
    "corporate_positions",
    "corporate_quote",
    "correct_corporate_movement",
    "create_corporate_movement",
    "held_titles",
    "is_corporate",
    "owns_corporate",
    "CorporateDataUnavailable",
]
