"""Tesouro Direto bonds, purchase by purchase.

Each purchase is a lot with its own date and price. A sale takes the oldest
lots of the same portfolio and platform first (PEPS), as the Treasury's
statement does.

Payments come from Tesouro Transparente (``tesouro_direto.py``):

- Coupons (Prefixado, IPCA+ and IGP-M+ com juros semestrais) on the payment
  day, to the bonds held the session before: the buy price goes ex-coupon a
  session before the sell price, so a purchase that session gets nothing,
  and a sale that session (at the price with the coupon) neither. Before
  mid-2012 the file has no coupons: Prefixado's is always R$ 48,808850; the
  others take the value the investor typed (``coupon`` movement) or stay
  missing.
- Installments (Educa+, Renda+): cash per bond each month, the same
  eligibility. Each one returns part of the cost, in the proportion of the
  installment to the bond's price the session before.
- Maturity: every bond left is redeemed at the Treasury's amount.

Income tax (estimated): the regressive table by the days since each
purchase (22,5% up to 180 days ... 15% above 720), on the gain of a sale or
maturity, on each coupon and on the income part of each installment. IOF
takes part of the gain of a sale in the first 29 days. B3's custody fee is
deducted from the base.

B3's custody fee (Ofício Circular 014/2024-VPC), accrued day by day
(calendar days, over 365) on the bonds' value at the sell price, from the
day after the purchase: 0,30% a year until 2018, 0,25% from 2019, 0,20%
from 2022. Tesouro Selic is exempt up to R$ 10.000 per investor (CPF) from
August 2020: the fee runs on the excess only (``taxable_share``). It was
charged on the first business day of January and July (when above
R$ 10,00) and at a sale or maturity; from 31/12/2024 at a sale, a coupon or
the maturity only, whichever comes first. Educa+ and Renda+ pay nothing
held to maturity: a sale pays a yearly rate by the time held (0,50%, 0,20%,
0,10%) over the amount sold and time held, and an installment above four
(Educa+) or six (Renda+) minimum wages pays 0,10% a year on the excess.

Results are before income tax and the custody fee, like a fund's quota:
what a sale, coupon or maturity withheld comes off the result when it
happens (``taxes`` and ``custody_paid``). These are estimates from the
Treasury's public prices: the statement rounds its own way.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, localcontext

from ..core.taxation import iof_rate, tax_rate
from ..market.calendar import B3
from ..models import BOND_MOVEMENTS, Movement
from ..sources.tesouro_direto import NTNF_COUPON, BondEntry, Payments, coupon_dates, installment_dates

ZERO = Decimal("0")
ONE = Decimal("1")
CENTS = Decimal("0.01")
TOLERANCE = Decimal("0.000001")
YEAR = Decimal("365")

PURCHASE, SALE, COUPON = BOND_MOVEMENTS

SELIC_EXEMPTION_FROM = date(2020, 8, 1)
SELIC_EXEMPT_STOCK = Decimal("10000")
# The last semiannual charge was in July 2024; from 31/12/2024 the fee goes
# with a sale, a coupon or the maturity.
EVENT_CHARGES_FROM = date(2024, 12, 31)
MIN_SEMIANNUAL_CHARGE = Decimal("10")
# Educa+ and Renda+: a sale's yearly rate by the years held, and the
# monthly installment exempt up to so many minimum wages.
SPECIAL_SALE_RATES = {
    "EDUCA": ((7, Decimal("0.005")), (14, Decimal("0.002")), (None, Decimal("0.001"))),
    "RENDA": ((10, Decimal("0.005")), (20, Decimal("0.002")), (None, Decimal("0.001"))),
}
SPECIAL_EXEMPT_WAGES = {"EDUCA": 4, "RENDA": 6}
SPECIAL_INSTALLMENT_RATE = Decimal("0.001")
# Minimum wage of each year (a later year takes the last one known).
MINIMUM_WAGES = {2023: Decimal("1320"), 2024: Decimal("1412"), 2025: Decimal("1518"), 2026: Decimal("1621")}


class BondLedgerError(ValueError):
    pass


def custody_rate(day: date) -> Decimal:
    if day < date(2019, 1, 1):
        return Decimal("0.003")
    if day < date(2022, 1, 1):
        return Decimal("0.0025")
    return Decimal("0.002")


def minimum_wage(year: int) -> Decimal:
    known = [y for y in MINIMUM_WAGES if y <= year]
    return MINIMUM_WAGES[max(known)] if known else MINIMUM_WAGES[min(MINIMUM_WAGES)]


def special_sale_rate(code: str, start: date, day: date) -> Decimal:
    years = Decimal((day - start).days) / YEAR
    for limit, rate in SPECIAL_SALE_RATES[code]:
        if limit is None or years < limit:
            return rate
    return ZERO


def previous_session(day: date) -> date:
    before = day - timedelta(days=1)
    while not B3.is_session(before):
        before -= timedelta(days=1)
    return before


def settlement_day(day: date) -> date:
    """A payment due on a weekend or holiday is made on the next business day."""
    return day if B3.is_session(day) else B3.next_session(day)


def semiannual_charge_days(first: date, through: date) -> list[date]:
    days = []
    for year in range(first.year, min(through.year, EVENT_CHARGES_FROM.year) + 1):
        for month in (1, 7):
            day = settlement_day(date(year, month, 1))
            if first < day <= through and day < EVENT_CHARGES_FROM:
                days.append(day)
    return days


@dataclass
class Lot:
    movement: Movement
    quantity: Decimal
    cost: Decimal
    # Custody fee accrued and not charged yet.
    accrued: Decimal = ZERO
    # Coupons and installments received, gross.
    received: Decimal = ZERO

    @property
    def day(self) -> date:
        return self.movement.movement_date

    @property
    def price(self) -> Decimal:
        return self.movement.unit_price

    @property
    def scope(self) -> tuple[int, int]:
        return self.movement.portfolio_id, self.movement.investment_account_id


@dataclass
class Figures:
    """Tax and fee of selling (or receiving) part of a lot."""

    gross: Decimal
    cost: Decimal
    gain: Decimal
    rate: Decimal
    bracket: str
    iof: Decimal
    custody: Decimal
    tax: Decimal

    @property
    def net(self) -> Decimal:
        return self.gross - self.iof - self.custody - self.tax


@dataclass
class BondEvent:
    """A payment of the Treasury (coupon, installment, maturity) or a
    semiannual custody charge, for one portfolio and platform."""

    kind: str  # coupon, installment, maturity, custody
    day: date
    portfolio_id: int
    investment_account_id: int
    quantity: Decimal = ZERO
    unit_value: Decimal = ZERO
    gross: Decimal = ZERO
    cost: Decimal = ZERO
    tax: Decimal = ZERO
    custody: Decimal = ZERO
    # tesouro: the Treasury's file; computed: Prefixado's fixed coupon;
    # user: typed by the investor; estimated: maturity without the file's amount.
    source: str = "tesouro"
    # The typed coupon (``bond_coupon`` movement) it came from.
    movement_id: int | None = None

    @property
    def net(self) -> Decimal:
        return self.gross - self.tax - self.custody


@dataclass
class Sale:
    movement: Movement
    quantity: Decimal
    gross: Decimal
    cost: Decimal
    # Estimates; the movement's own withholding, IOF and fee prevail.
    tax: Decimal
    iof: Decimal
    custody: Decimal


@dataclass(frozen=True)
class Missing:
    """A payment due while bonds were held, with no amount known."""

    kind: str
    day: date
    portfolio_id: int
    investment_account_id: int
    quantity: Decimal


@dataclass
class Snapshot:
    quantity: Decimal = ZERO
    cost: Decimal = ZERO


@dataclass
class DayFlows:
    purchases: Decimal = ZERO
    sales: Decimal = ZERO
    distributions: Decimal = ZERO
    # Income tax, IOF and custody fee made final that day.
    kept: Decimal = ZERO


@dataclass
class BondLedger:
    lots: dict[tuple[int, int], list[Lot]] = field(default_factory=dict)
    sales: list[Sale] = field(default_factory=list)
    events: list[BondEvent] = field(default_factory=list)
    snapshots: dict[date, Snapshot] = field(default_factory=dict)
    flows: dict[date, DayFlows] = field(default_factory=dict)
    purchases: Decimal = ZERO
    proceeds: Decimal = ZERO  # sales and maturity, gross
    income: Decimal = ZERO  # coupons and installments, gross
    realized: Decimal = ZERO  # before income tax and custody fee
    taxes: Decimal = ZERO  # IR and IOF withheld
    custody_paid: Decimal = ZERO
    # Payments due while bonds were held, with no amount known (typed or published).
    missing: list[Missing] = field(default_factory=list)
    matured_on: date | None = None
    clamped: list[Movement] = field(default_factory=list)

    def open_lots(self) -> list[Lot]:
        return sorted(
            (lot for lots in self.lots.values() for lot in lots if lot.quantity > 0),
            key=lambda lot: (lot.day, lot.movement.id or 0),
        )

    @property
    def quantity(self) -> Decimal:
        return sum((lot.quantity for lot in self.open_lots()), ZERO)

    @property
    def cost(self) -> Decimal:
        return sum((lot.cost for lot in self.open_lots()), ZERO)

    @property
    def accrued(self) -> Decimal:
        return sum((lot.accrued for lot in self.open_lots()), ZERO)

    def flow(self, day: date) -> DayFlows:
        return self.flows.setdefault(day, DayFlows())


def scope_lots(ledger: BondLedger, portfolio_id: int, account_id: int) -> list[Lot]:
    return sorted(
        (lot for lot in ledger.lots.get((portfolio_id, account_id), []) if lot.quantity > 0),
        key=lambda lot: (lot.day, lot.movement.id or 0),
    )


def available(ledger: BondLedger, portfolio_id: int, account_id: int) -> Decimal:
    return sum((lot.quantity for lot in scope_lots(ledger, portfolio_id, account_id)), ZERO)


def figures(
    lot: Lot, quantity: Decimal, cost: Decimal, price: Decimal, day: date, entry: BondEntry, *, maturity: bool = False
) -> Figures:
    """IR, IOF and custody fee of selling ``quantity`` bonds of a lot (of
    ``cost``) at ``price`` on ``day`` (or redeeming them at maturity)."""
    gross = quantity * price
    gain = gross - cost
    code = entry.family.code
    share = quantity / lot.quantity if lot.quantity else ONE
    if code in SPECIAL_SALE_RATES:
        custody = (
            ZERO if maturity else gross * special_sale_rate(code, lot.day, day) * Decimal((day - lot.day).days) / YEAR
        )
    else:
        custody = lot.accrued * share
    rate, bracket = tax_rate("long_term", lot.day, day)
    iof = ZERO if maturity else iof_rate("long_term", lot.day, day) * max(gain, ZERO)
    tax = rate * max(gain - iof - custody, ZERO)
    return Figures(gross, cost, gain, rate, bracket, iof, custody, tax)


def sale_estimate(
    ledger: BondLedger,
    portfolio_id: int,
    account_id: int,
    quantity: Decimal,
    price: Decimal,
    day: date,
    entry: BondEntry,
) -> tuple[Decimal, Decimal, Decimal]:
    """IR, IOF and custody fee a sale would withhold, oldest lots first."""
    left, tax, iof, custody = quantity, ZERO, ZERO, ZERO
    for lot in scope_lots(ledger, portfolio_id, account_id):
        if left <= 0:
            break
        take = min(left, lot.quantity)
        part = figures(lot, take, lot.cost * take / lot.quantity, price, day, entry)
        tax, iof, custody = tax + part.tax, iof + part.iof, custody + part.custody
        left -= take
    return tax, iof, custody


@dataclass
class _Payment:
    kind: str  # coupon, installment
    nominal: date
    day: date
    amount: Decimal | None  # per bond; None: unknown
    source: str


def _schedule(
    entry: BondEntry,
    payments: Payments,
    first: date,
    through: date,
    typed: list[Movement],
    published_through: date | None,
) -> list[_Payment]:
    """Coupons and installments from the first movement on: the Treasury's,
    else the fixed Prefixado coupon, else the one typed (per scope, applied
    later), else unknown."""
    end = min(through, entry.maturity)
    items: list[_Payment] = []
    for kind, official, nominal_days in (
        ("coupon", payments.coupons, coupon_dates(entry, first, end)),
        ("installment", payments.installments, installment_dates(entry, first, end)),
    ):
        used = set()
        for nominal in nominal_days:
            match = next(
                (
                    (day, amount)
                    for day, amount in official
                    if nominal <= day <= nominal + timedelta(days=7) and day not in used
                ),
                None,
            )
            if match is not None:
                used.add(match[0])
                items.append(_Payment(kind, nominal, match[0], match[1], "tesouro"))
                continue
            day = settlement_day(nominal)
            if day > through:
                continue
            if kind == "coupon" and entry.family.code == "NTNF":
                items.append(_Payment(kind, nominal, day, NTNF_COUPON, "computed"))
                continue
            # The file comes out a few days late: a recent payment is not missing yet.
            if published_through is not None and day > published_through - timedelta(days=3):
                continue
            items.append(_Payment(kind, nominal, day, None, "missing"))
        # A payment of the file outside the nominal days (rare) still counts.
        for day, amount in official:
            if day not in used and first <= day <= through and day < entry.maturity:
                items.append(_Payment(kind, day, day, amount, "tesouro"))
    return sorted(items, key=lambda item: (item.day, item.kind))


def replay(
    movements: Iterable[Movement],
    prices: dict[date, Decimal],
    payments: Payments,
    entry: BondEntry,
    through: date,
    *,
    days: Iterable[date] = (),
    published_through: date | None = None,
    taxable_share: Callable[[int, date], Decimal] | None = None,
    strict: bool = False,
    exact: Iterable[int] = (),
    checked_from: date | None = None,
) -> BondLedger:
    """Lots, payments, sales and fees up to ``through``; holdings on ``days``.

    ``prices``: the sell price of each day. ``taxable_share(portfolio, day)``:
    the part of a Tesouro Selic position that pays the custody fee (the
    excess over R$ 10.000 of the investor's Selic bonds). Reading never
    fails; saving a movement checks it (``exact``) and the sales after it."""
    exact = set(exact)
    if strict:
        checked_from = date.min
    with localcontext() as ctx:
        ctx.prec = 50
        ledger = BondLedger()
        items = sorted(
            (m for m in movements if m.deleted_at is None and m.movement_date <= through),
            key=lambda m: (m.movement_date, m.movement_type != PURCHASE, m.id or 0),
        )
        trades = [m for m in items if m.movement_type in (PURCHASE, SALE)]
        typed = [m for m in items if m.movement_type == COUPON]
        if not trades:
            return ledger
        first = trades[0].movement_date
        schedule = _schedule(entry, payments, first, through, typed, published_through)
        redemption = payments.redemption
        if redemption is None and entry.maturity <= through:
            redemption = (settlement_day(entry.maturity), _fallback_redemption(entry, prices))
        charges = semiannual_charge_days(first, through) if entry.family.code not in SPECIAL_SALE_RATES else []
        timeline: dict[date, list] = {}
        for movement in trades:
            timeline.setdefault(movement.movement_date, [])
        for item in schedule:
            timeline.setdefault(item.day, [])
        for day in charges:
            timeline.setdefault(day, [])
        if redemption is not None and redemption[0] <= through:
            timeline.setdefault(redemption[0], [])
        wanted = sorted(set(days))
        for day in [*wanted, *(d for d in prices if first <= d <= through), through]:
            if day >= first:
                timeline.setdefault(day, [])
        by_day: dict[date, list[Movement]] = {}
        for movement in trades:
            by_day.setdefault(movement.movement_date, []).append(movement)
        payments_on: dict[date, list[_Payment]] = {}
        for item in schedule:
            payments_on.setdefault(item.day, []).append(item)
        charge_days = set(charges)
        mark: Decimal | None = None
        last = first
        snapshot_days = set(wanted)
        for day in sorted(timeline):
            _accrue(ledger, entry, last, day, mark, taxable_share)
            last = day
            if ledger.matured_on is None:
                for item in payments_on.get(day, []):
                    _pay(ledger, entry, item, typed, prices)
                if day in charge_days:
                    _charge_semiannual(ledger, day)
                if redemption is not None and day == redemption[0]:
                    _mature(ledger, entry, day, redemption[1], estimated=payments.redemption is None)
            for movement in by_day.get(day, []):
                checked = checked_from is not None and movement.movement_date >= checked_from
                check = "exact" if movement.id in exact else "checked" if checked else None
                if ledger.matured_on is not None:
                    if check is not None:
                        raise BondLedgerError(
                            f"O título venceu em {entry.maturity:%d/%m/%Y}: não há operação depois disso."
                        )
                    ledger.clamped.append(movement)
                    continue
                if movement.movement_type == PURCHASE:
                    _purchase(ledger, movement)
                else:
                    _sell(ledger, movement, entry, check)
            if day in prices:
                mark = prices[day]
            elif mark is None and day in by_day:
                mark = by_day[day][0].unit_price  # Before any price, the trade's.
            if day in snapshot_days:
                ledger.snapshots[day] = Snapshot(ledger.quantity, ledger.cost)
        return ledger


def _fallback_redemption(entry: BondEntry, prices: dict[date, Decimal]) -> Decimal:
    """Maturity before the Treasury's file: Prefixado pays R$ 1.000; the
    others, the last sell price."""
    if entry.family.indexer == "prefixado":
        return Decimal("1000")
    return prices[max(prices)] if prices else ZERO


def _accrue(
    ledger: BondLedger,
    entry: BondEntry,
    start: date,
    end: date,
    mark: Decimal | None,
    taxable_share: Callable[[int, date], Decimal] | None,
) -> None:
    if end <= start or entry.family.code in SPECIAL_SALE_RATES:
        return
    days = Decimal((end - start).days)
    rate = custody_rate(end)
    for lot in ledger.open_lots():
        price = mark if mark is not None else lot.price
        share = ONE
        if entry.family.code == "LFT" and end >= SELIC_EXEMPTION_FROM and taxable_share is not None:
            share = taxable_share(lot.movement.portfolio_id, start)
        lot.accrued += lot.quantity * price * rate * days / YEAR * share


def _purchase(ledger: BondLedger, movement: Movement) -> None:
    lot = Lot(
        movement=movement, quantity=movement.quantity, cost=movement.quantity * movement.unit_price + movement.fees
    )
    ledger.lots.setdefault(lot.scope, []).append(lot)
    ledger.purchases += lot.cost
    ledger.flow(movement.movement_date).purchases += lot.cost


def _units(value: Decimal) -> str:
    text = f"{value.quantize(Decimal('0.01')).normalize():,f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _sell(ledger: BondLedger, movement: Movement, entry: BondEntry, check: str | None) -> None:
    lots = scope_lots(ledger, movement.portfolio_id, movement.investment_account_id)
    held = sum((lot.quantity for lot in lots), ZERO)
    wanted = movement.quantity
    if wanted - held > TOLERANCE:
        if check is None:
            ledger.clamped.append(movement)
            wanted = held
        else:
            raise BondLedgerError(
                f"A venda de {_units(wanted)} títulos em {movement.movement_date:%d/%m/%Y} excede os {_units(held)} "
                "que havia nesta plataforma e portfólio nessa data. "
                "Confira a data, a quantidade e as compras anteriores."
            )
    left, cost, tax, iof, custody = min(wanted, held), ZERO, ZERO, ZERO, ZERO
    for lot in lots:
        if left <= 0:
            break
        take = lot.quantity if left >= lot.quantity or lot.quantity - left <= TOLERANCE else left
        share = take / lot.quantity
        part_cost = lot.cost * share
        part = figures(lot, take, part_cost, movement.unit_price, movement.movement_date, entry)
        cost, tax, iof, custody = cost + part_cost, tax + part.tax, iof + part.iof, custody + part.custody
        lot.accrued -= lot.accrued * share if entry.family.code not in SPECIAL_SALE_RATES else ZERO
        lot.quantity -= take
        lot.cost -= part_cost
        if lot.quantity <= TOLERANCE:
            lot.quantity, lot.cost, lot.accrued = ZERO, ZERO, ZERO
        left -= take
    gross = (movement.quantity * movement.unit_price).quantize(CENTS)
    ledger.sales.append(Sale(movement, movement.quantity, gross, cost, tax, iof, custody))
    ledger.proceeds += gross
    ledger.realized += gross - cost
    # What the statement withheld (the form fills in the estimates).
    ledger.taxes += movement.withholding_tax + movement.iof
    ledger.custody_paid += movement.fees
    flow = ledger.flow(movement.movement_date)
    flow.sales += gross
    flow.kept += movement.withholding_tax + movement.iof + movement.fees


def _eligible(ledger: BondLedger, day: date) -> dict[tuple[int, int], list[Lot]]:
    """Lots that receive a payment of ``day``: bought before the session
    before it (that session's purchase is already ex)."""
    cutoff = previous_session(day)
    grouped: dict[tuple[int, int], list[Lot]] = {}
    for lot in ledger.open_lots():
        if lot.day < cutoff:
            grouped.setdefault(lot.scope, []).append(lot)
    return grouped


def _pay(
    ledger: BondLedger, entry: BondEntry, item: _Payment, typed: list[Movement], prices: dict[date, Decimal]
) -> None:
    eligible = _eligible(ledger, item.day)
    before = [d for d in prices if d < item.day]
    mark = prices[max(before)] if before else None
    for scope, lots in eligible.items():
        amount, source = item.amount, item.source
        quantity = sum((lot.quantity for lot in lots), ZERO)
        own = None
        if amount is None:
            own = next(
                (
                    m
                    for m in typed
                    if (m.portfolio_id, m.investment_account_id) == scope
                    and item.nominal - timedelta(days=3) <= m.movement_date <= item.nominal + timedelta(days=10)
                ),
                None,
            )
            if own is None:
                ledger.missing.append(Missing(item.kind, item.day, scope[0], scope[1], quantity))
                continue
            amount, source = own.unit_price, "user"
        event = BondEvent(
            kind=item.kind,
            day=item.day,
            portfolio_id=scope[0],
            investment_account_id=scope[1],
            quantity=quantity,
            unit_value=amount,
            source=source,
            movement_id=own.id if own else None,
        )
        excess_share = ZERO
        if item.kind == "installment" and entry.family.code in SPECIAL_EXEMPT_WAGES:
            total = quantity * amount
            exempt = SPECIAL_EXEMPT_WAGES[entry.family.code] * minimum_wage(item.day.year)
            excess_share = (total - exempt) / total if total > exempt else ZERO
        for lot in lots:
            gross = lot.quantity * amount
            rate, _ = tax_rate("long_term", lot.day, item.day)
            if item.kind == "coupon":
                # From 31/12/2024 the fee accrued goes with the coupon.
                custody = lot.accrued if item.day >= EVENT_CHARGES_FROM else ZERO
                lot.accrued -= custody
                cost = ZERO
                income = gross
            else:
                fraction = amount / mark if mark else ONE / max(_installments_left(entry, item.day), 1)
                cost = lot.cost * min(fraction, ONE)
                lot.cost -= cost
                income = gross - cost
                custody = gross * excess_share * SPECIAL_INSTALLMENT_RATE * Decimal((item.day - lot.day).days) / YEAR
            tax = rate * max(income - custody, ZERO)
            lot.received += gross
            event.gross += gross
            event.cost += cost
            event.tax += tax
            event.custody += custody
        if own is not None and own.withholding_tax > 0:
            event.tax = own.withholding_tax  # What the statement withheld.
        ledger.events.append(event)
        ledger.income += event.gross
        ledger.realized += event.gross - event.cost
        ledger.taxes += event.tax
        ledger.custody_paid += event.custody
        flow = ledger.flow(item.day)
        flow.distributions += event.gross
        flow.kept += event.tax + event.custody


def _installments_left(entry: BondEntry, day: date) -> int:
    return len(installment_dates(entry, day, entry.maturity))


def _charge_semiannual(ledger: BondLedger, day: date) -> None:
    for scope, lots in ledger.lots.items():
        due = sum((lot.accrued for lot in lots if lot.quantity > 0), ZERO)
        if due <= MIN_SEMIANNUAL_CHARGE:
            continue  # Carried to the next charge.
        quantity = ZERO
        for lot in lots:
            if lot.quantity > 0:
                quantity += lot.quantity
                lot.accrued = ZERO
        ledger.events.append(
            BondEvent(
                kind="custody",
                day=day,
                portfolio_id=scope[0],
                investment_account_id=scope[1],
                quantity=quantity,
                custody=due,
                source="computed",
            )
        )
        ledger.custody_paid += due
        ledger.flow(day).kept += due


def _mature(ledger: BondLedger, entry: BondEntry, day: date, amount: Decimal, *, estimated: bool) -> None:
    for scope, lots in ledger.lots.items():
        held = [lot for lot in lots if lot.quantity > 0]
        if not held:
            continue
        event = BondEvent(
            kind="maturity",
            day=day,
            portfolio_id=scope[0],
            investment_account_id=scope[1],
            unit_value=amount,
            source="estimated" if estimated else "tesouro",
        )
        for lot in held:
            part = figures(lot, lot.quantity, lot.cost, amount, day, entry, maturity=True)
            event.quantity += lot.quantity
            event.gross += part.gross
            event.cost += lot.cost
            event.tax += part.tax
            event.custody += part.custody
            lot.quantity, lot.cost, lot.accrued = ZERO, ZERO, ZERO
        ledger.events.append(event)
        ledger.proceeds += event.gross
        ledger.realized += event.gross - event.cost
        ledger.taxes += event.tax
        ledger.custody_paid += event.custody
        flow = ledger.flow(day)
        flow.sales += event.gross
        flow.kept += event.tax + event.custody
    ledger.matured_on = day
