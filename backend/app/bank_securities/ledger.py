"""Bank-issued fixed income marked to the curve: CDB, RDB, LC, LCI, LCA, LCD.

A title is its issuer, product, indexer and rate, maturity and whether it
can be redeemed any day (liquidez diária). Each application is a lot that
grows from its own day by the title's rate; nothing is read from a market
price. The value of R$ 1 applied on ``start`` is ``G(day) / G(start)``, the
title's index ``G`` (``index``):

- Prefixado: ``(1 + taxa) ^ (du / 252)``, business days (``du``) by the
  national calendar.
- % do CDI: the product, over the business days, of ``1 + CDI × pct``,
  CDI as Banco Central's SGS 12 publishes it (percent per day); each day's
  rate accrues to the next business day, as in B3's DI index.
- CDI + spread: ``(1 + CDI) × (1 + spread) ^ (1 / 252)`` per business day.
- IPCA +: as Tesouro's NTN-B. The inflation index steps on the 15th: on the
  15th of a month it takes the previous month's IPCA in full; between two
  15ths it grows by the month's IPCA pro rata by calendar days. A month
  without IPCA yet takes the last one published (and is corrected when it
  comes out). The real rate accrues by business days over 252.

Past business days are the days of the CDI series (exact); beyond its last
day the national calendar, and the last CDI published repeats.

A redemption is an amount: it takes the oldest lots of the same portfolio
and platform first (PEPS), each at its value on the curve.

A title bought in the secondary market is operated by quantity and unit
price (``by_unit``): its rate is the purchase's (taxa de compra, what the
note shows; the issue's rate and date are seldom known), and each purchase
grows from the PU paid by that rate, as the broker marks it. The premium
(ágio) or discount (deságio) over the issuer's curve is in that rate: for a
prefixado the lot reaches, at maturity, what the issuer pays. A sale takes
its quantity from the oldest lots and receives ``quantity × PU de venda``,
whatever the curve says; the gain is the proceeds over the price paid.

A full
redemption (``bank_redeem_all``) closes every lot at whatever the bank paid,
which may differ from the curve (an early redemption by the bank's price).
On the maturity day everything left is redeemed at the curve's value.

Income tax (estimated): the regressive table of fixed income by the days
of each lot (22,5% up to 180 days ... 15% above 720) on the gain; IOF on the
gain in the first 29 days. LCI, LCA and LCD are exempt for individuals.
Results are before taxes; what a redemption withheld comes off when it
happens, as with Tesouro Direto.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal, localcontext

from ..core.taxation import iof_rate, tax_rate
from ..market.calendar import NATIONAL
from ..models import BANK_MOVEMENTS, Movement

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")
CENTS = Decimal("0.01")
DAYS_A_YEAR = Decimal("252")
INDEX_PLACES = Decimal("1e-16")

BUY, REDEEM, REDEEM_ALL = BANK_MOVEMENTS

# CDB and RDB are deposits (``/bank-deposits``); the letters are securities
# (``/bank-securities``).
DEPOSITS = ("CDB", "RDB")
SECURITIES = ("LCI", "LCA", "LCD", "LC")
PRODUCTS = DEPOSITS + SECURITIES
PRODUCT_NAMES = {
    "CDB": "Certificado de Depósito Bancário",
    "RDB": "Recibo de Depósito Bancário",
    "LCI": "Letra de Crédito Imobiliário",
    "LCA": "Letra de Crédito do Agronegócio",
    "LCD": "Letra de Crédito do Desenvolvimento",
    "LC": "Letra de Câmbio",
}
# Exempt from income tax for individuals (Lei 11.033/2004; LCD, Lei 14.937/2024).
EXEMPT = ("LCI", "LCA", "LCD")
INDEXERS = ("prefixado", "cdi", "cdi_spread", "ipca")
# A redemption above the curve by up to this much (the bank's rounding) is still whole.
REDEMPTION_SLACK = Decimal("0.005")
# A sale of every unit held, up to rounding, closes the lot.
QUANTITY_SLACK = Decimal("1e-8")


class BankLedgerError(ValueError):
    pass


def _number(value: Decimal) -> str:
    text = f"{value.normalize():f}"
    return text.replace(".", ",")


def kind_of(product: str) -> str:
    return "deposit" if product in DEPOSITS else "security"


def rate_label(indexer: str, value: Decimal) -> str:
    rate = _number(value)
    if indexer == "prefixado":
        return f"{rate}% a.a."
    if indexer == "cdi":
        return f"{rate}% do CDI"
    if indexer == "cdi_spread":
        return f"CDI + {rate}% a.a."
    return f"IPCA + {rate}% a.a."


BY_UNIT_LABELS = {"prefixado": "Prefixado", "cdi": "% do CDI", "cdi_spread": "CDI +", "ipca": "IPCA +"}


@dataclass(frozen=True)
class BankTerms:
    """A title's terms: what makes two applications the same title."""

    product: str
    issuer: str  # CNPJ root, 8 digits
    issuer_name: str
    indexer: str
    # Prefixado: % a year; cdi: % of the CDI; cdi_spread and ipca: % a year over
    # the index. Zero for a title by unit: the rate is each purchase's.
    rate: Decimal
    maturity: date
    daily_liquidity: bool
    # Bought in the secondary market: each operation a quantity at a unit
    # price, each purchase at its own rate (taxa de compra, ``Movement.rate``).
    by_unit: bool = False

    @property
    def code(self) -> str:
        parts = [
            self.product,
            self.issuer,
            self.indexer,
            _number(self.rate),
            self.maturity.isoformat(),
            "1" if self.daily_liquidity else "0",
        ]
        if self.by_unit:
            parts.append("PU")
        key = "|".join(parts)
        return f"{self.product}-{self.issuer}-{hashlib.sha1(key.encode()).hexdigest()[:10].upper()}"

    @property
    def kind(self) -> str:
        return kind_of(self.product)

    @property
    def exempt(self) -> bool:
        return self.product in EXEMPT

    @property
    def rate_label(self) -> str:
        if self.by_unit:
            # Each purchase has its own rate.
            return BY_UNIT_LABELS[self.indexer]
        return rate_label(self.indexer, self.rate)

    def at(self, rate: Decimal) -> BankTerms:
        """These terms at another rate (a purchase's, by unit)."""
        return replace(self, rate=rate)

    @property
    def name(self) -> str:
        return f"{self.product} {short_issuer(self.issuer_name)} {self.rate_label} {self.maturity:%m/%Y}"

    def as_metadata(self) -> dict:
        data = {
            "product": self.product,
            "issuer": self.issuer,
            "issuer_name": self.issuer_name,
            "indexer": self.indexer,
            "rate": _number(self.rate).replace(",", "."),
            "maturity": self.maturity.isoformat(),
            "daily_liquidity": self.daily_liquidity,
        }
        if self.by_unit:
            data["by_unit"] = True
        return data

    @classmethod
    def from_metadata(cls, data: dict) -> BankTerms:
        return cls(
            product=data["product"],
            issuer=data["issuer"],
            issuer_name=data["issuer_name"],
            indexer=data["indexer"],
            rate=Decimal(data["rate"]),
            maturity=date.fromisoformat(data["maturity"]),
            daily_liquidity=bool(data["daily_liquidity"]),
            by_unit=bool(data.get("by_unit", False)),
        )


COMPANY_WORDS = {
    "S.A.",
    "S/A",
    "SA",
    "S.A",
    "LTDA",
    "LTDA.",
    "-",
    "BANCO",
    "MÚLTIPLO",
    "MULTIPLO",
    "COMERCIAL",
    "DE",
    "INVESTIMENTO",
    "INVESTIMENTOS",
}


def short_issuer(name: str) -> str:
    """ "BANCO XP S.A." → "XP"; the whole name when nothing is left."""
    words = [word for word in name.replace(",", " ").split() if word.upper() not in COMPANY_WORDS][:3] or name.split()
    if not name.isupper():
        return " ".join(words)
    # Acronyms stay (XP, BTG, C6); connectors go lower case; the rest, title case.
    return " ".join(
        word.lower() if word in ("DO", "DA", "DOS", "DAS", "E") else word if len(word) <= 3 else word.title()
        for word in words
    )


# The curve -----------------------------------------------------------------


@dataclass
class Curve:
    """The indexes a title needs: CDI per business day (percent per day,
    SGS 12) and IPCA per month (percent, dated the month's first day)."""

    cdi: dict[date, Decimal] = field(default_factory=dict)
    ipca: dict[date, Decimal] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._cdi_days = sorted(self.cdi)
        self._ipca_months = sorted(self.ipca)

    @property
    def cdi_through(self) -> date | None:
        return self._cdi_days[-1] if self._cdi_days else None

    @property
    def ipca_through(self) -> date | None:
        return self._ipca_months[-1] if self._ipca_months else None

    def business(self, day: date) -> bool:
        if self._cdi_days and self._cdi_days[0] <= day <= self._cdi_days[-1]:
            return day in self.cdi
        return NATIONAL.is_session(day)

    def cdi_on(self, day: date) -> Decimal | None:
        """The day's CDI; after the last published, the last one."""
        if day in self.cdi:
            return self.cdi[day]
        if self._cdi_days and day > self._cdi_days[-1]:
            return self.cdi[self._cdi_days[-1]]
        return None

    def ipca_of(self, month: date) -> Decimal | None:
        if month in self.ipca:
            return self.ipca[month]
        if self._ipca_months and month > self._ipca_months[-1]:
            return self.ipca[self._ipca_months[-1]]
        return None

    def index(self, terms: BankTerms, start: date, end: date) -> dict[date, Decimal]:
        """``G`` on every calendar day from ``start`` (1) to ``end``."""
        with localcontext() as ctx:
            ctx.prec = 40
            pct = terms.rate / HUNDRED
            daily = (ONE + pct) ** (ONE / DAYS_A_YEAR) if terms.indexer in ("prefixado", "cdi_spread", "ipca") else ONE
            values: dict[date, Decimal] = {}
            # A business day's accrual shows on the next one; a weekend keeps Friday's value.
            growth = pending = ONE
            day = start
            inflation = _Inflation(self, start) if terms.indexer == "ipca" else None
            while day <= end:
                if self.business(day):
                    growth *= pending
                    if terms.indexer == "prefixado" or terms.indexer == "ipca":
                        pending = daily
                    else:
                        cdi = self.cdi_on(day)
                        rate = cdi / HUNDRED if cdi is not None else ZERO
                        pending = ONE + rate * pct if terms.indexer == "cdi" else (ONE + rate) * daily
                values[day] = (growth * inflation.factor(day) if inflation else growth).quantize(INDEX_PLACES)
                day += timedelta(days=1)
            return values

    def missing(self, terms: BankTerms, start: date, end: date) -> list[str]:
        """What the index of these days estimates: CDI or IPCA not published."""
        notes = []
        if terms.indexer in ("cdi", "cdi_spread"):
            if not self._cdi_days or self._cdi_days[0] > start:
                notes.append("O CDI do período ainda não foi importado do Banco Central: rendimento zero nesses dias.")
            elif self._cdi_days[-1] < previous_business(end):
                notes.append(f"CDI publicado até {self._cdi_days[-1]:%d/%m/%Y}; depois, repetido o último.")
        if terms.indexer == "ipca":
            if not self._ipca_months or self._ipca_months[0] > _anchor(start).replace(day=1):
                notes.append("O IPCA do período ainda não foi importado do Banco Central.")
            else:
                last = self._ipca_months[-1]
                needed = _anchor(end).replace(day=1)
                if last < needed:
                    notes.append(
                        f"IPCA publicado até {last:%m/%Y}; os meses seguintes repetem o último, "
                        "como na projeção da NTN-B."
                    )
        return notes


def previous_business(day: date) -> date:
    before = day - timedelta(days=1)
    while not NATIONAL.is_session(before):
        before -= timedelta(days=1)
    return before


def _fifteenth(year: int, month: int) -> date:
    if month > 12:
        year, month = year + 1, month - 12
    if month < 1:
        year, month = year - 1, month + 12
    return date(year, month, 15)


def _anchor(day: date) -> date:
    """The last 15th on or before the day."""
    return date(day.year, day.month, 15) if day.day >= 15 else _fifteenth(day.year, day.month - 1)


class _Inflation:
    """The NTN-B's inflation index from ``start`` (1 there): steps of the
    month's IPCA between 15ths, pro rata by calendar days."""

    def __init__(self, curve: Curve, start: date) -> None:
        self.curve = curve
        self.anchor = _anchor(start)
        self.levels: dict[date, Decimal] = {self.anchor: ONE}
        self.base = self._at(start)

    def _level(self, fifteenth: date) -> Decimal:
        if fifteenth in self.levels:
            return self.levels[fifteenth]
        previous = _fifteenth(fifteenth.year, fifteenth.month - 1)
        level = self._level(previous) * (ONE + self._rate(previous))
        self.levels[fifteenth] = level
        return level

    def _rate(self, fifteenth: date) -> Decimal:
        """From the 15th of a month to the next: that month's IPCA."""
        found = self.curve.ipca_of(fifteenth.replace(day=1))
        return found / HUNDRED if found is not None else ZERO

    def _at(self, day: date) -> Decimal:
        anchor = _anchor(day)
        following = _fifteenth(anchor.year, anchor.month + 1)
        elapsed = Decimal((day - anchor).days)
        span = Decimal((following - anchor).days)
        return self._level(anchor) * (ONE + self._rate(anchor)) ** (elapsed / span)

    def factor(self, day: date) -> Decimal:
        return self._at(day) / self.base


# The ledger ----------------------------------------------------------------


@dataclass
class Lot:
    movement: Movement
    units: Decimal  # value = units × G(day)
    cost: Decimal
    # Titles operated by unit price: how many are left in the lot.
    quantity: Decimal | None = None
    # The rate it grows by: the title's, or (by unit) the purchase's.
    rate: Decimal = ZERO
    # After the issuer's liquidation: its value there is multiplied by this
    # (what the FGC paid over the curve's value), and grows no more.
    mark: Decimal = ONE

    @property
    def day(self) -> date:
        return self.movement.movement_date

    @property
    def scope(self) -> tuple[int, int]:
        return self.movement.portfolio_id, self.movement.investment_account_id


@dataclass
class Figures:
    gross: Decimal
    cost: Decimal
    gain: Decimal
    rate: Decimal
    bracket: str
    iof: Decimal
    tax: Decimal

    @property
    def net(self) -> Decimal:
        return self.gross - self.iof - self.tax


def figures(terms: BankTerms, start: date, day: date, gross: Decimal, cost: Decimal) -> Figures:
    """IR and IOF of redeeming ``gross`` of a lot (of ``cost``) on ``day``."""
    gain = gross - cost
    if terms.exempt:
        return Figures(gross, cost, gain, ZERO, "isento", ZERO, ZERO)
    rate, bracket = tax_rate("long_term", start, day)
    iof = iof_rate("long_term", start, day) * max(gain, ZERO)
    return Figures(gross, cost, gain, rate, bracket, iof, rate * max(gain - iof, ZERO))


@dataclass
class Redemption:
    movement: Movement
    gross: Decimal
    cost: Decimal
    tax: Decimal  # estimates; the movement's own withholding and IOF prevail
    iof: Decimal
    # Titles operated by unit price: the curve's value of what was sold.
    curve_value: Decimal | None = None


@dataclass
class Maturity:
    day: date
    portfolio_id: int
    investment_account_id: int
    gross: Decimal = ZERO
    cost: Decimal = ZERO
    tax: Decimal = ZERO
    iof: Decimal = ZERO

    @property
    def net(self) -> Decimal:
        return self.gross - self.tax - self.iof


@dataclass
class Snapshot:
    cost: Decimal = ZERO
    value: Decimal = ZERO


@dataclass
class DayFlows:
    purchases: Decimal = ZERO
    sales: Decimal = ZERO
    distributions: Decimal = ZERO
    kept: Decimal = ZERO


@dataclass
class BankLedger:
    # ``G`` of the title's rate (by unit: the first purchase's), from the first operation.
    index: dict[date, Decimal] = field(default_factory=dict)
    # ``G`` of each rate a lot grows by (by unit), over the same days.
    curves: dict[Decimal, dict[date, Decimal]] = field(default_factory=dict)
    lots: dict[tuple[int, int], list[Lot]] = field(default_factory=dict)
    redemptions: list[Redemption] = field(default_factory=list)
    maturities: list[Maturity] = field(default_factory=list)
    snapshots: dict[date, Snapshot] = field(default_factory=dict)
    flows: dict[date, DayFlows] = field(default_factory=dict)
    purchases: Decimal = ZERO
    proceeds: Decimal = ZERO
    realized: Decimal = ZERO
    taxes: Decimal = ZERO
    matured_on: date | None = None
    clamped: list[Movement] = field(default_factory=list)
    # The issuer's liquidation (decree), when it falls within the title's
    # life: from then on, nothing accrues and the lots are worth what the
    # FGC (or the liquidator) paid; the first scope's mark, for the chart.
    liquidated_on: date | None = None
    liquidation_mark: Decimal = ONE

    def open_lots(self) -> list[Lot]:
        return sorted(
            (lot for lots in self.lots.values() for lot in lots if lot.units > 0),
            key=lambda lot: (lot.day, lot.movement.id or 0),
        )

    def index_of(self, lot: Lot) -> dict[date, Decimal]:
        return self.curves.get(lot.rate, self.index)

    def value_of(self, lot: Lot, day: date) -> Decimal:
        if self.liquidated_on is not None and day >= self.liquidated_on:
            return lot.units * self.index_of(lot)[self.liquidated_on] * lot.mark
        return lot.units * self.index_of(lot)[day]

    def unit_index(self, day: date) -> Decimal | None:
        """The title's index on a day, as its chart draws it: frozen (and
        marked) after the issuer's liquidation."""
        if self.liquidated_on is not None and day >= self.liquidated_on:
            base = self.index.get(self.liquidated_on)
            return base * self.liquidation_mark if base is not None else None
        return self.index.get(day)

    def quantity(self, lots: Iterable[Lot] | None = None) -> Decimal | None:
        """Units held (titles operated by unit price), else ``None``."""
        lots = self.open_lots() if lots is None else list(lots)
        if not lots or any(lot.quantity is None for lot in lots):
            return None
        return sum((lot.quantity for lot in lots), ZERO)

    def value(self, day: date) -> Decimal:
        return sum((self.value_of(lot, day) for lot in self.open_lots()), ZERO)

    @property
    def cost(self) -> Decimal:
        return sum((lot.cost for lot in self.open_lots()), ZERO)

    def flow(self, day: date) -> DayFlows:
        return self.flows.setdefault(day, DayFlows())


def scope_lots(ledger: BankLedger, portfolio_id: int, account_id: int) -> list[Lot]:
    return sorted(
        (lot for lot in ledger.lots.get((portfolio_id, account_id), []) if lot.units > 0),
        key=lambda lot: (lot.day, lot.movement.id or 0),
    )


def unit_value(ledger: BankLedger, lots: list[Lot], day: date) -> Decimal | None:
    """The average unit's value on the curve of its purchase (titles
    operated by unit price)."""
    quantity = ledger.quantity(lots)
    if not quantity or day not in ledger.index:
        return None
    return sum((ledger.value_of(lot, day) for lot in lots), ZERO) / quantity


def available(ledger: BankLedger, portfolio_id: int, account_id: int, day: date) -> Decimal:
    if day not in ledger.index:
        return ZERO
    return sum((ledger.value_of(lot, day) for lot in scope_lots(ledger, portfolio_id, account_id)), ZERO)


def redemption_estimate(
    ledger: BankLedger,
    terms: BankTerms,
    portfolio_id: int,
    account_id: int,
    amount: Decimal,
    day: date,
    whole: bool = False,
    quantity: Decimal | None = None,
) -> tuple[Decimal, Decimal]:
    """IR and IOF a redemption of ``amount`` would withhold, oldest lots
    first; with ``quantity`` (titles by unit price), a sale of that many
    units for ``amount``."""
    left, tax, iof = amount, ZERO, ZERO
    lots = scope_lots(ledger, portfolio_id, account_id)
    total = sum((ledger.value_of(lot, day) for lot in lots), ZERO)
    if quantity is not None and not whole:
        price = amount / quantity
        for lot in lots:
            if quantity <= 0:
                break
            take = min(quantity, lot.quantity or ZERO)
            share = take / lot.quantity if lot.quantity else ZERO
            part = figures(terms, lot.day, day, take * price, lot.cost * share)
            quantity -= take
            tax, iof = tax + part.tax, iof + part.iof
        return tax, iof
    for lot in lots:
        value = ledger.value_of(lot, day)
        if whole:
            share = value / total if total else ZERO
            part = figures(terms, lot.day, day, amount * share, lot.cost)
        else:
            if left <= 0:
                break
            take = min(left, value)
            part = figures(terms, lot.day, day, take, lot.cost * take / value if value else ZERO)
            left -= take
        tax, iof = tax + part.tax, iof + part.iof
    return tax, iof


def replay(
    movements: Iterable[Movement],
    terms: BankTerms,
    curve: Curve,
    through: date,
    *,
    days: Iterable[date] = (),
    strict: bool = False,
    exact: Iterable[int] = (),
    checked_from: date | None = None,
    liquidated_on: date | None = None,
) -> BankLedger:
    """Lots, redemptions and maturity up to ``through``; cost and value on
    ``days``. ``liquidated_on``: the issuer's liquidation (``_liquidate``)."""
    exact = set(exact)
    if strict:
        checked_from = date.min
    with localcontext() as ctx:
        ctx.prec = 40
        ledger = BankLedger()
        items = sorted(
            (m for m in movements if m.deleted_at is None and m.movement_date <= through),
            key=lambda m: (m.movement_date, m.movement_type != BUY, m.id or 0),
        )
        if not items:
            return ledger
        first = items[0].movement_date
        end = max(min(through, terms.maturity), first)
        # By unit, a curve for each purchase's rate; the title's index is the first's.
        rates = [purchase_rate(terms, m) for m in items if m.movement_type == BUY] or [terms.rate]
        for rate in rates:
            if rate not in ledger.curves:
                ledger.curves[rate] = curve.index(terms.at(rate), first, end)
        ledger.index = ledger.curves[rates[0]]
        by_day: dict[date, list[Movement]] = {}
        for movement in items:
            by_day.setdefault(movement.movement_date, []).append(movement)
        wanted = sorted(d for d in set(days) if d >= first)
        liquidation = liquidated_on if liquidated_on is not None and first <= liquidated_on <= end else None
        timeline = sorted(
            set(by_day)
            | set(wanted)
            | ({terms.maturity} if terms.maturity <= through else set())
            | ({liquidation} if liquidation is not None else set())
        )
        for day in timeline:
            if liquidation is not None and ledger.liquidated_on is None and day >= liquidation:
                _liquidate(ledger, liquidation, items)
            if ledger.matured_on is None and day >= terms.maturity:
                _mature(ledger, terms)
            for movement in by_day.get(day, []):
                checked = checked_from is not None and movement.movement_date >= checked_from
                check = "exact" if movement.id in exact else "checked" if checked else None
                if ledger.matured_on is not None:
                    if check is not None:
                        raise BankLedgerError(
                            f"O título venceu em {terms.maturity:%d/%m/%Y}: não há operação depois disso."
                        )
                    ledger.clamped.append(movement)
                    continue
                if movement.movement_type == BUY:
                    _buy(ledger, terms, movement)
                elif terms.by_unit and movement.movement_type == REDEEM:
                    _sell(ledger, terms, movement, check)
                else:
                    _redeem(ledger, terms, movement, check)
            if day in wanted:
                at = min(day, end)
                ledger.snapshots[day] = Snapshot(ledger.cost, ledger.value(at) if ledger.matured_on is None else ZERO)
        return ledger


def purchase_rate(terms: BankTerms, movement: Movement) -> Decimal:
    """The rate a purchase grows by: by unit, its own; else the title's."""
    if terms.by_unit and movement.rate is not None:
        return movement.rate
    return terms.rate


def _buy(ledger: BankLedger, terms: BankTerms, movement: Movement) -> None:
    # Grows from what was paid (by unit: the PU paid) by its rate.
    principal = movement.quantity * movement.unit_price
    rate = purchase_rate(terms, movement)
    lot = Lot(
        movement=movement,
        units=principal / ledger.curves[rate][movement.movement_date],
        cost=principal + movement.fees,
        quantity=movement.quantity if terms.by_unit else None,
        rate=rate,
    )
    ledger.lots.setdefault(lot.scope, []).append(lot)
    ledger.purchases += lot.cost
    ledger.flow(movement.movement_date).purchases += lot.cost


def _money(value: Decimal) -> str:
    text = f"{value.quantize(CENTS):,.2f}"
    return "R$ " + text.replace(",", "X").replace(".", ",").replace("X", ".")


def _redeem(ledger: BankLedger, terms: BankTerms, movement: Movement, check: str | None) -> None:
    day = movement.movement_date
    lots = scope_lots(ledger, movement.portfolio_id, movement.investment_account_id)
    values = [ledger.value_of(lot, day) for lot in lots]
    held = sum(values, ZERO)
    gross = (movement.quantity * movement.unit_price).quantize(CENTS)
    # Up to the curve (and a little above it, the bank's rounding) is the whole position.
    whole = movement.movement_type == REDEEM_ALL or (held > 0 and gross >= held - CENTS)
    if not lots or (movement.movement_type != REDEEM_ALL and gross > held * (ONE + REDEMPTION_SLACK) + ONE):
        if check is not None:
            raise BankLedgerError(
                f"O resgate de {_money(gross)} em {day:%d/%m/%Y} excede os {_money(held)} na curva nesta plataforma "
                "e portfólio nessa data. Confira a data, o valor e as aplicações anteriores, ou registre um "
                "resgate total pelo valor que o banco pagou."
            )
        ledger.clamped.append(movement)
        whole = bool(lots)
    cost = tax = iof = ZERO
    left = gross
    for lot, value in zip(lots, values, strict=False):
        if whole:
            share = ONE
            taken = gross * value / held if held else ZERO
        else:
            if left <= 0:
                break
            taken = min(left, value)
            share = taken / value if value else ONE
            left -= taken
        part_cost = lot.cost * share
        part = figures(terms, lot.day, day, taken, part_cost)
        cost, tax, iof = cost + part_cost, tax + part.tax, iof + part.iof
        lot.units -= lot.units * share
        lot.cost -= part_cost
        if share == ONE or ledger.value_of(lot, day) < CENTS:
            lot.units, lot.cost = ZERO, ZERO
    ledger.redemptions.append(Redemption(movement, gross, cost, tax, iof))
    ledger.proceeds += gross
    ledger.realized += gross - cost
    ledger.taxes += movement.withholding_tax + movement.iof
    flow = ledger.flow(day)
    flow.sales += gross
    flow.kept += movement.withholding_tax + movement.iof + movement.fees


def _units(value: Decimal) -> str:
    return _number(value.quantize(Decimal("1e-8")))


def _sell(ledger: BankLedger, terms: BankTerms, movement: Movement, check: str | None) -> None:
    """A sale (or redemption) of a quantity at a unit price: the oldest lots
    first, whatever the curve's value."""
    day = movement.movement_date
    lots = scope_lots(ledger, movement.portfolio_id, movement.investment_account_id)
    held = sum((lot.quantity or ZERO for lot in lots), ZERO)
    wanted = movement.quantity
    if wanted > held + QUANTITY_SLACK:
        if check is not None:
            raise BankLedgerError(
                f"A venda de {_units(wanted)} títulos em {day:%d/%m/%Y} excede os {_units(held)} nesta "
                "plataforma e portfólio nessa data. Confira a data, a quantidade e as compras anteriores."
            )
        ledger.clamped.append(movement)
        wanted = held
    gross = (wanted * movement.unit_price).quantize(CENTS)
    cost = tax = iof = curve_value = ZERO
    left = wanted
    for lot in lots:
        if left <= 0:
            break
        take = left if lot.quantity - left > QUANTITY_SLACK else lot.quantity
        share = take / lot.quantity
        part_cost = lot.cost * share
        part = figures(terms, lot.day, day, take * movement.unit_price, part_cost)
        cost, tax, iof = cost + part_cost, tax + part.tax, iof + part.iof
        curve_value += ledger.value_of(lot, day) * share
        lot.units -= lot.units * share
        lot.cost -= part_cost
        lot.quantity -= take
        left -= take
        if lot.quantity <= QUANTITY_SLACK:
            lot.units, lot.cost, lot.quantity = ZERO, ZERO, ZERO
    ledger.redemptions.append(Redemption(movement, gross, cost, tax, iof, curve_value))
    ledger.proceeds += gross
    ledger.realized += gross - cost
    ledger.taxes += movement.withholding_tax + movement.iof
    flow = ledger.flow(day)
    flow.sales += gross
    flow.kept += movement.withholding_tax + movement.iof + movement.fees


def _liquidate(ledger: BankLedger, day: date, items: list[Movement]) -> None:
    """The issuer's liquidation: the title stops accruing on the decree's
    day, and is worth what the FGC (or the liquidator) owes for it, the
    issuer's curve up to then. That figure is the full redemption recorded
    after it, when there is one: a title bought at a discount (deságio) gains
    there, one bought at a premium (ágio) loses. Before it is recorded, the
    curve's value of the day stands."""
    marks = []
    for scope, lots in ledger.lots.items():
        held = [lot for lot in lots if lot.units > 0]
        value = sum((ledger.value_of(lot, day) for lot in held), ZERO)
        paid = next(
            (
                m.quantity * m.unit_price
                for m in items
                if m.movement_type == REDEEM_ALL
                and m.movement_date >= day
                and (m.portfolio_id, m.investment_account_id) == scope
            ),
            None,
        )
        mark = paid / value if paid is not None and value > 0 else ONE
        for lot in held:
            lot.mark = mark
        if held:
            marks.append(mark)
    ledger.liquidated_on = day
    ledger.liquidation_mark = marks[0] if marks else ONE


def _mature(ledger: BankLedger, terms: BankTerms) -> None:
    day = terms.maturity
    for scope, lots in ledger.lots.items():
        held = [lot for lot in lots if lot.units > 0]
        if not held:
            continue
        event = Maturity(day=day, portfolio_id=scope[0], investment_account_id=scope[1])
        for lot in held:
            gross = ledger.value_of(lot, day).quantize(CENTS)
            part = figures(terms, lot.day, day, gross, lot.cost)
            event.gross += gross
            event.cost += lot.cost
            event.tax += part.tax
            event.iof += part.iof
            lot.units, lot.cost = ZERO, ZERO
            if lot.quantity is not None:
                lot.quantity = ZERO
        ledger.maturities.append(event)
        ledger.proceeds += event.gross
        ledger.realized += event.gross - event.cost
        ledger.taxes += event.tax + event.iof
        flow = ledger.flow(day)
        flow.sales += event.gross
        flow.kept += event.tax + event.iof
    ledger.matured_on = day
