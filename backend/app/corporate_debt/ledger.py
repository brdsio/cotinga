"""Debentures, CRI and CRA, purchase by purchase.

Each purchase is a lot (quantity, cost); a sale takes the oldest lots of the
same portfolio and platform first (PEPS). Payments are per unit
(``corporate_data.DebtEvent``) and go to the lots bought before their
record day:

- interest, premium and other payments: income;
- amortization: returns part of the cost, in the proportion of the amount to
  the unit's value on the curve the day before; the rest is income;
- maturity and early redemption: pay what is left and close the lots;
- incorporation of interest: no cash;
- a payment the issuer did not make (SND's "NÃO LIQUIDADO") is not received:
  it is listed as unpaid.

Value of a unit:

- Debenture: on the curve of the purchase, the PU on the SND's curve (the
  issue's rate) times the ratio of the price paid to it on the purchase day,
  which goes to 1 at maturity, geometrically by the days left. A purchase at
  a discount in the secondary market earns its own rate, not the issue's
  plus a gain on day one; one at the curve stays on the issue's curve. An
  estimate: the exact curve would price each future payment at the
  purchase's rate. ANBIMA's indicative price is not used: its history is
  only the last days, and ANBIMA Data's API asks for a reCAPTCHA token.
- CRI and CRA: the value per certificate the securitizer reports to CVM each
  month (the series' value over its certificates), on the month's last day,
  carried until the next report; before the first report after a purchase,
  the price paid. (``own_curve``, a curve of the purchase price by the
  title's rate, stays for a title whose reports are not to be trusted.)

Income tax (estimated): the regressive table of fixed income by the days of
each lot, on income and on gains; IOF in the first 29 days of a sale.
Incentivized debentures (Lei 12.431), CRI and CRA are exempt for
individuals. Results are before taxes; what a sale withheld (and the
estimate of each payment's tax) comes off when it happens.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, localcontext

from ..core.taxation import iof_rate, tax_rate
from ..models import CORPORATE_MOVEMENTS, Movement
from ..sources.corporate_data import DebtEvent

ZERO = Decimal("0")
ONE = Decimal("1")
CENTS = Decimal("0.01")
TOLERANCE = Decimal("0.000001")

BUY, SELL, INTEREST, AMORTIZE = CORPORATE_MOVEMENTS
INCOME_KINDS = ("interest", "premium", "other")
CLOSING_KINDS = ("maturity", "redemption")


class CorporateLedgerError(ValueError):
    pass


@dataclass
class Lot:
    movement: Movement
    quantity: Decimal
    cost: Decimal
    received: Decimal = ZERO
    # CRI and CRA: the unit's value on the lot's curve at ``anchor``.
    unit: Decimal = ZERO
    anchor: date | None = None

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


def figures(exempt: bool, start: date, day: date, gross: Decimal, cost: Decimal, *, sale: bool = True) -> Figures:
    gain = gross - cost
    if exempt:
        return Figures(gross, cost, gain, ZERO, "isento", ZERO, ZERO)
    rate, bracket = tax_rate("long_term", start, day)
    iof = iof_rate("long_term", start, day) * max(gain, ZERO) if sale else ZERO
    return Figures(gross, cost, gain, rate, bracket, iof, rate * max(gain - iof, ZERO))


@dataclass
class Payment:
    """A payment to one portfolio and platform."""

    kind: str
    label: str
    day: date
    portfolio_id: int
    investment_account_id: int
    quantity: Decimal
    unit_value: Decimal
    gross: Decimal = ZERO
    cost: Decimal = ZERO
    tax: Decimal = ZERO
    source: str = "snd"  # snd, cvm, user, estimated
    movement_id: int | None = None

    @property
    def net(self) -> Decimal:
        return self.gross - self.tax


@dataclass(frozen=True)
class Unpaid:
    label: str
    day: date
    portfolio_id: int
    investment_account_id: int
    quantity: Decimal
    unit_value: Decimal


@dataclass
class Sale:
    movement: Movement
    quantity: Decimal
    gross: Decimal
    cost: Decimal
    tax: Decimal
    iof: Decimal


@dataclass
class Snapshot:
    quantity: Decimal = ZERO
    cost: Decimal = ZERO
    value: Decimal = ZERO


@dataclass
class DayFlows:
    purchases: Decimal = ZERO
    sales: Decimal = ZERO
    distributions: Decimal = ZERO
    kept: Decimal = ZERO


@dataclass
class Pricing:
    """How a unit is valued. ``marks``: a debenture's prices by day (the PU
    on the SND's curve) or a CRI or CRA's monthly values. ``index``: CRI and
    CRA's curve factor G by day (calendar days), None when the rate is
    unknown. ``curve``: a debenture's PU on the curve by day, for the share
    of an amortization in the cost. With ``maturity``, ``purchase_curve``
    values a debenture's lots on the curve of each purchase."""

    marks: dict[date, Decimal] = field(default_factory=dict)
    curve: dict[date, Decimal] = field(default_factory=dict)
    index: Callable[[date], Decimal | None] | None = None
    own_curve: bool = False
    maturity: date | None = None
    purchase_curve: bool = False

    def __post_init__(self) -> None:
        self._mark_days = sorted(self.marks)
        self._curve_days = sorted(self.curve)

    @staticmethod
    def _at(days: list[date], day: date) -> date | None:
        from bisect import bisect_right

        at = bisect_right(days, day) - 1
        return days[at] if at >= 0 else None

    @classmethod
    def _last(cls, days: list[date], values: dict[date, Decimal], day: date) -> Decimal | None:
        found = cls._at(days, day)
        return values[found] if found is not None else None

    def mark(self, day: date) -> Decimal | None:
        return self._last(self._mark_days, self.marks, day)

    def curve_on(self, day: date) -> Decimal | None:
        return self._last(self._curve_days, self.curve, day)

    def curve_before(self, day: date) -> Decimal | None:
        return self._last(self._curve_days, self.curve, day - timedelta(days=1))

    def purchase_value(self, lot: Lot, day: date) -> Decimal:
        """A debenture lot's unit on the curve of its purchase."""
        paid = lot.movement.unit_price
        then, now = self.curve_on(lot.day), self.curve_on(day)
        if not then or now is None:
            return paid
        ratio = paid / then
        if self.maturity is not None and lot.day < self.maturity:
            left = Decimal((self.maturity - day).days) / Decimal((self.maturity - lot.day).days)
            ratio = ratio ** min(max(left, ZERO), ONE)
        return now * ratio

    def grow(self, lot: Lot, day: date) -> Decimal:
        """A CRI or CRA lot's unit value on ``day``."""
        if self.index is None or lot.anchor is None:
            return lot.unit
        start, end = self.index(lot.anchor), self.index(day)
        return lot.unit * end / start if start and end else lot.unit

    def unit_value(self, lot: Lot, day: date) -> Decimal:
        """A debenture on the curve of its purchase. A CRI or CRA: the last
        mark on or before ``day``; a mark older than the purchase (a month
        that ended before it) gives way to the price paid."""
        if self.own_curve:
            return self.grow(lot, day)
        if self.purchase_curve:
            return self.purchase_value(lot, day)
        from bisect import bisect_right

        at = bisect_right(self._mark_days, day) - 1
        if at < 0 or self._mark_days[at] < lot.day:
            return lot.movement.unit_price
        return self.marks[self._mark_days[at]]


@dataclass
class CorporateLedger:
    lots: dict[tuple[int, int], list[Lot]] = field(default_factory=dict)
    sales: list[Sale] = field(default_factory=list)
    payments: list[Payment] = field(default_factory=list)
    unpaid: list[Unpaid] = field(default_factory=list)
    snapshots: dict[date, Snapshot] = field(default_factory=dict)
    flows: dict[date, DayFlows] = field(default_factory=dict)
    purchases: Decimal = ZERO
    proceeds: Decimal = ZERO  # sales (less their costs), maturity and redemptions, before taxes
    income: Decimal = ZERO  # interest, premiums and the income part of amortizations
    realized: Decimal = ZERO
    taxes: Decimal = ZERO
    closed_on: date | None = None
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

    def value(self, pricing: Pricing, day: date) -> Decimal:
        return sum((lot.quantity * pricing.unit_value(lot, day) for lot in self.open_lots()), ZERO)

    def issue_value(self, pricing: Pricing, day: date) -> Decimal | None:
        """A debenture's value on the issue's curve (the SND's PU)."""
        unit = pricing.curve_on(day)
        return self.quantity * unit if unit is not None else None

    def flow(self, day: date) -> DayFlows:
        return self.flows.setdefault(day, DayFlows())


def scope_lots(ledger: CorporateLedger, portfolio_id: int, account_id: int) -> list[Lot]:
    return sorted(
        (lot for lot in ledger.lots.get((portfolio_id, account_id), []) if lot.quantity > 0),
        key=lambda lot: (lot.day, lot.movement.id or 0),
    )


def available(ledger: CorporateLedger, portfolio_id: int, account_id: int) -> Decimal:
    return sum((lot.quantity for lot in scope_lots(ledger, portfolio_id, account_id)), ZERO)


def sale_estimate(
    ledger: CorporateLedger,
    exempt: bool,
    portfolio_id: int,
    account_id: int,
    quantity: Decimal,
    price: Decimal,
    day: date,
) -> tuple[Decimal, Decimal]:
    left, tax, iof = quantity, ZERO, ZERO
    for lot in scope_lots(ledger, portfolio_id, account_id):
        if left <= 0:
            break
        take = min(left, lot.quantity)
        part = figures(exempt, lot.day, day, take * price, lot.cost * take / lot.quantity)
        tax, iof, left = tax + part.tax, iof + part.iof, left - take
    return tax, iof


@dataclass(frozen=True)
class ScheduledEvent:
    event: DebtEvent
    # Lots bought before this day receive it (SND: the payment day; CVM: the month's first day).
    record: date


def _units(value: Decimal) -> str:
    text = f"{value.quantize(Decimal('0.01')).normalize():,f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def replay(
    movements: Iterable[Movement],
    events: Iterable[ScheduledEvent],
    pricing: Pricing,
    exempt: bool,
    through: date,
    *,
    maturity: date | None = None,
    days: Iterable[date] = (),
    strict: bool = False,
    exact: Iterable[int] = (),
    checked_from: date | None = None,
) -> CorporateLedger:
    """Lots, payments and sales up to ``through``; holdings on ``days``.
    ``maturity``: CRI and CRA without a maturity payment are redeemed on the
    curve that day (an estimate)."""
    exact = set(exact)
    if strict:
        checked_from = date.min
    with localcontext() as ctx:
        ctx.prec = 40
        ledger = CorporateLedger()
        items = sorted(
            (m for m in movements if m.deleted_at is None and m.movement_date <= through),
            key=lambda m: (m.movement_date, m.movement_type != BUY, m.id or 0),
        )
        trades = [m for m in items if m.movement_type in (BUY, SELL)]
        typed = [m for m in items if m.movement_type in (INTEREST, AMORTIZE)]
        if not trades:
            return ledger
        first = trades[0].movement_date
        scheduled = sorted(
            (item for item in events if first < item.event.day <= through),
            key=lambda item: (item.event.day, item.event.kind in CLOSING_KINDS),
        )
        by_day: dict[date, list] = {}
        for movement in trades:
            by_day.setdefault(movement.movement_date, []).append(("trade", movement))
        for item in scheduled:
            by_day.setdefault(item.event.day, []).append(("event", item))
        for movement in typed:
            by_day.setdefault(movement.movement_date, []).append(("typed", movement))
        if (
            maturity is not None
            and first < maturity <= through
            and not any(item.event.kind in CLOSING_KINDS for item in scheduled)
        ):
            by_day.setdefault(maturity, []).append(("maturity", None))
        wanted = sorted(d for d in set(days) if d >= first)
        for day in sorted(set(by_day) | set(wanted)):
            # Payments first: a purchase that day does not receive them.
            for kind, item in sorted(by_day.get(day, []), key=lambda pair: pair[0] == "trade"):
                if kind == "event":
                    _pay(ledger, item, pricing, exempt, typed)
                elif kind == "typed":
                    _typed(ledger, item, pricing, exempt)
                elif kind == "maturity":
                    _mature(ledger, day, pricing, exempt)
                else:
                    movement = item
                    checked = checked_from is not None and movement.movement_date >= checked_from
                    check = "exact" if movement.id in exact else "checked" if checked else None
                    if ledger.closed_on is not None and not ledger.open_lots() and movement.movement_type == SELL:
                        if check is not None:
                            raise CorporateLedgerError(
                                f"O título foi resgatado em {ledger.closed_on:%d/%m/%Y}: "
                                "não há o que vender depois disso."
                            )
                        ledger.clamped.append(movement)
                        continue
                    if movement.movement_type == BUY:
                        _buy(ledger, movement, pricing)
                    else:
                        _sell(ledger, movement, exempt, check)
            if day in wanted:
                ledger.snapshots[day] = Snapshot(ledger.quantity, ledger.cost, ledger.value(pricing, day))
        return ledger


def _buy(ledger: CorporateLedger, movement: Movement, pricing: Pricing) -> None:
    lot = Lot(
        movement=movement,
        quantity=movement.quantity,
        cost=movement.quantity * movement.unit_price + movement.fees,
        unit=movement.unit_price,
        anchor=movement.movement_date,
    )
    ledger.lots.setdefault(lot.scope, []).append(lot)
    ledger.purchases += lot.cost
    ledger.flow(movement.movement_date).purchases += lot.cost


def _sell(ledger: CorporateLedger, movement: Movement, exempt: bool, check: str | None) -> None:
    lots = scope_lots(ledger, movement.portfolio_id, movement.investment_account_id)
    held = sum((lot.quantity for lot in lots), ZERO)
    wanted = movement.quantity
    if wanted - held > TOLERANCE:
        if check is not None:
            raise CorporateLedgerError(
                f"A venda de {_units(wanted)} títulos em {movement.movement_date:%d/%m/%Y} excede os {_units(held)} "
                "que havia nesta plataforma e portfólio nessa data. "
                "Confira a data, a quantidade e as compras anteriores."
            )
        ledger.clamped.append(movement)
        wanted = held
    left, cost, tax, iof = wanted, ZERO, ZERO, ZERO
    for lot in lots:
        if left <= 0:
            break
        take = lot.quantity if left >= lot.quantity or lot.quantity - left <= TOLERANCE else left
        part_cost = lot.cost * take / lot.quantity
        part = figures(exempt, lot.day, movement.movement_date, take * movement.unit_price, part_cost)
        cost, tax, iof = cost + part_cost, tax + part.tax, iof + part.iof
        lot.quantity -= take
        lot.cost -= part_cost
        if lot.quantity <= TOLERANCE:
            lot.quantity, lot.cost = ZERO, ZERO
        left -= take
    gross = (movement.quantity * movement.unit_price).quantize(CENTS)
    ledger.sales.append(Sale(movement, movement.quantity, gross, cost, tax, iof))
    # The sale's costs come off what it brings, as a purchase's join its cost.
    received = gross - movement.fees
    ledger.proceeds += received
    ledger.realized += received - cost
    ledger.taxes += movement.withholding_tax + movement.iof
    flow = ledger.flow(movement.movement_date)
    flow.sales += received
    flow.kept += movement.withholding_tax + movement.iof


def _eligible(ledger: CorporateLedger, record: date) -> dict[tuple[int, int], list[Lot]]:
    grouped: dict[tuple[int, int], list[Lot]] = {}
    for lot in ledger.open_lots():
        if lot.day < record:
            grouped.setdefault(lot.scope, []).append(lot)
    return grouped


def _apply(
    ledger: CorporateLedger,
    payment: Payment,
    lots: list[Lot],
    kind: str,
    amount: Decimal,
    day: date,
    pricing: Pricing,
    exempt: bool,
) -> None:
    """One payment of ``amount`` per unit to ``lots`` (one scope)."""
    for lot in lots:
        gross = lot.quantity * amount
        before = pricing.grow(lot, day) if pricing.own_curve else (pricing.curve_before(day) or lot.movement.unit_price)
        if kind in CLOSING_KINDS:
            cost = lot.cost
        elif kind == "amortization":
            cost = lot.cost * min(amount / before, ONE) if before else ZERO
        else:
            cost = ZERO
        part = figures(exempt, lot.day, day, gross, cost, sale=False)
        lot.received += gross
        payment.gross += gross
        payment.cost += cost
        payment.tax += part.tax
        if pricing.own_curve:
            lot.unit, lot.anchor = max(before - amount, ZERO), day
        if kind in CLOSING_KINDS:
            lot.quantity, lot.cost = ZERO, ZERO
        else:
            lot.cost -= cost
    ledger.payments.append(payment)
    if kind in CLOSING_KINDS:
        ledger.proceeds += payment.gross
        ledger.closed_on = day
    else:
        ledger.income += payment.gross - payment.cost
    ledger.realized += payment.gross - payment.cost
    ledger.taxes += payment.tax
    flow = ledger.flow(day)
    if kind in CLOSING_KINDS:
        flow.sales += payment.gross
    else:
        flow.distributions += payment.gross
    flow.kept += payment.tax


def _pay(ledger: CorporateLedger, item: ScheduledEvent, pricing: Pricing, exempt: bool, typed: list[Movement]) -> None:
    event = item.event
    if event.kind == "capitalization":
        return
    for scope, lots in _eligible(ledger, item.record).items():
        quantity = sum((lot.quantity for lot in lots), ZERO)
        if not event.settled:
            ledger.unpaid.append(Unpaid(event.label, event.day, scope[0], scope[1], quantity, event.amount))
            continue
        # A payment typed from the statement in the same month replaces CVM's.
        if event.source == "cvm" and any(
            (m.portfolio_id, m.investment_account_id) == scope
            and m.movement_date.replace(day=1) == event.day.replace(day=1)
            and (m.movement_type == AMORTIZE) == (event.kind == "amortization")
            for m in typed
        ):
            continue
        payment = Payment(
            kind=event.kind,
            label=event.label,
            day=event.day,
            portfolio_id=scope[0],
            investment_account_id=scope[1],
            quantity=quantity,
            unit_value=event.amount,
            source=event.source,
        )
        _apply(ledger, payment, lots, event.kind, event.amount, event.day, pricing, exempt)


def _typed(ledger: CorporateLedger, movement: Movement, pricing: Pricing, exempt: bool) -> None:
    """A payment typed from the statement (CRI and CRA): per unit, to the
    lots of its platform bought before the day."""
    kind = "amortization" if movement.movement_type == AMORTIZE else "interest"
    lots = [
        lot
        for lot in _eligible(ledger, movement.movement_date).get(
            (movement.portfolio_id, movement.investment_account_id), []
        )
    ]
    if not lots:
        return
    quantity = sum((lot.quantity for lot in lots), ZERO)
    payment = Payment(
        kind=kind,
        label="Amortização" if kind == "amortization" else "Juros",
        day=movement.movement_date,
        portfolio_id=movement.portfolio_id,
        investment_account_id=movement.investment_account_id,
        quantity=quantity,
        unit_value=movement.unit_price,
        source="user",
        movement_id=movement.id,
    )
    _apply(ledger, payment, lots, kind, movement.unit_price, movement.movement_date, pricing, exempt)
    if movement.withholding_tax > 0:
        ledger.taxes += movement.withholding_tax - payment.tax
        ledger.flow(movement.movement_date).kept += movement.withholding_tax - payment.tax
        payment.tax = movement.withholding_tax


def _mature(ledger: CorporateLedger, day: date, pricing: Pricing, exempt: bool) -> None:
    """CRI and CRA without a maturity payment reported: what is left at the curve."""
    for scope, lots in _eligible(ledger, day + timedelta(days=1)).items():
        for lot in lots:
            value = pricing.unit_value(lot, day)
            payment = Payment(
                kind="maturity",
                label="Vencimento",
                day=day,
                portfolio_id=scope[0],
                investment_account_id=scope[1],
                quantity=lot.quantity,
                unit_value=value,
                source="estimated",
            )
            _apply(ledger, payment, [lot], "maturity", value, day, pricing, exempt)
