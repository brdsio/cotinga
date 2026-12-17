"""Funds and pension plans, application by application.

Each application (or pension contribution) is a lot with its own quota,
date and tax table. A redemption takes the oldest lots first (PEPS), within
the same portfolio, platform and plan (PGBL and VGBL are separate plans).

Come-cotas: on the last business day of May and November, open-ended funds
withhold income tax on the gain since the application or the previous
come-cotas, at the lowest rate of the table (15% long term, 20% short
term), by cancelling quotas. Equity funds and pension plans never pay it.
The day is the fund's last quota of the month, taken once a quota of a later
day shows the month is complete. A quota below the last base pays nothing
and keeps the base, so the loss offsets the next gains.

Tax on redemption, per quota: the table's rate (by the days held) on the
gain since the application, minus what come-cotas already paid; never
below zero. IOF takes part of the gain in the first 29 days (fixed income
and multimarket funds). Pension plans: the regressive table by the age of
each contribution; the progressive one withholds 15% (the annual return
adjusts it). PGBL is taxed on the whole amount, VGBL only on the gain.

Results are before income tax, as the fund's own quota: the come-cotas
withheld from the quotas still held (``Lot.withheld``) or from those
redeemed counts back into them, so a fund's result follows its quota.

These are estimates from CVM's quotas: the platform's statement rounds
quotas and taxes its own way.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, localcontext

from ..core.taxation import COME_COTAS, REGIME_NAMES, iof_rate, percent, tax_rate
from ..models import Movement

ZERO = Decimal("0")
CENTS = Decimal("0.01")
# Remainders of a redemption below this many quotas are rounding, not a shortfall.
TOLERANCE = Decimal("0.000001")


class FundLedgerError(ValueError):
    pass


def amount_of(movement: Movement) -> Decimal:
    """The money of a movement, in cents: quotas come from the amount typed
    and its quota rounded to twelve places, which leaves a hair."""
    return (movement.quantity * movement.unit_price).quantize(CENTS)


@dataclass
class ComeCotas:
    day: date
    quota: Decimal
    rate: Decimal
    quantity: Decimal  # quotas cancelled
    amount: Decimal  # tax withheld, quantity times quota


@dataclass
class Lot:
    movement: Movement
    regime: str
    plan: str | None
    quantity: Decimal
    cost: Decimal
    # The quota of the last come-cotas (the application's at first).
    base_quota: Decimal
    # Tax come-cotas already withheld, per quota still held.
    prepaid: Decimal = ZERO
    come_cotas: list[ComeCotas] = field(default_factory=list)
    # Come-cotas of the quotas still held: tax (in money) and quotas cancelled.
    withheld: Decimal = ZERO
    cancelled: Decimal = ZERO

    @property
    def day(self) -> date:
        return self.movement.movement_date

    @property
    def quota(self) -> Decimal:
        return self.movement.unit_price

    @property
    def applied_quantity(self) -> Decimal:
        return self.movement.quantity

    @property
    def amount(self) -> Decimal:
        return amount_of(self.movement)


@dataclass
class Estimate:
    gross: Decimal
    cost: Decimal
    gain: Decimal
    rate: Decimal
    bracket: str
    tax: Decimal
    iof: Decimal

    @property
    def net(self) -> Decimal:
        return self.gross - self.tax - self.iof


def estimate(lot: Lot, quantity: Decimal, cost: Decimal, quota: Decimal, day: date, product: str) -> Estimate:
    """Tax on redeeming ``quantity`` quotas of a lot (of ``cost``) at ``quota`` on ``day``."""
    gross = quantity * quota
    gain = gross - cost
    rate, bracket = tax_rate(lot.regime, lot.day, day)
    if product == "pension":
        base = gross if lot.plan == "PGBL" else max(gain, ZERO)
        return Estimate(gross, cost, gain, rate, bracket, base * rate, ZERO)
    iof = iof_rate(lot.regime, lot.day, day) * max(gain, ZERO)
    # Per quota: the table on the gain since the application, less come-cotas.
    due = rate * (quota - lot.quota) * quantity - lot.prepaid * quantity - rate * iof
    return Estimate(gross, cost, gain, rate, bracket, max(due, ZERO), iof)


@dataclass
class Redemption:
    movement: Movement
    quantity: Decimal
    gross: Decimal
    cost: Decimal
    tax: Decimal  # estimated; the movement's own withholding prevails when informed
    iof: Decimal
    # Come-cotas withheld earlier from the quotas redeemed.
    withheld: Decimal = ZERO
    # A redemption of more quotas than come-cotas left (see ``_redeem``): the
    # part of the calculated come-cotas it shows was not taken, and what the
    # extra quotas brought.
    undone: Decimal = ZERO
    restored: Decimal = ZERO

    @property
    def result(self) -> Decimal:
        """Before income tax, like the fund's quota."""
        return self.gross - self.cost + self.withheld


@dataclass
class Snapshot:
    quantity: Decimal = ZERO
    cost: Decimal = ZERO


@dataclass
class FundLedger:
    # By plan: portfolio, platform and, in pension, PGBL/VGBL and the table.
    lots: dict[tuple[int, int, str | None, str | None], list[Lot]] = field(default_factory=dict)
    redemptions: list[Redemption] = field(default_factory=list)
    # Every come-cotas of every lot, with the lot it hit.
    come_cotas: list[tuple[Lot, ComeCotas]] = field(default_factory=list)
    snapshots: dict[date, Snapshot] = field(default_factory=dict)
    purchases: Decimal = ZERO
    sales: Decimal = ZERO
    realized: Decimal = ZERO
    # Come-cotas months whose last quota CVM has not confirmed yet.
    pending_come_cotas: list[date] = field(default_factory=list)
    # Redemptions larger than the quotas left after come-cotas, taken as all.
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
    def withheld(self) -> Decimal:
        """Come-cotas withheld from the quotas still held."""
        return sum((lot.withheld for lot in self.open_lots()), ZERO)

    @property
    def come_cotas_paid(self) -> Decimal:
        """Every come-cotas, less what the redemptions show was not taken."""
        charged = sum((event.amount for _, event in self.come_cotas), ZERO)
        return charged - sum((redemption.undone for redemption in self.redemptions), ZERO)


def come_cotas_days(quotes: dict[date, Decimal], first: date, through: date) -> tuple[list[date], list[date]]:
    """Last quota of each May and November since ``first``, and the months
    still waiting for it (no quota of a later day yet). A month ``through``
    cuts short charges nothing: its last quota is after ``through``."""
    days, pending = [], []
    known = sorted(quotes)
    for year in range(first.year, through.year + 1):
        for month in (5, 11):
            end = date(year, month, calendar.monthrange(year, month)[1])
            if end < first or date(year, month, 1) > through:
                continue
            inside = [day for day in known if day.year == year and day.month == month]
            later = any(day > end for day in known)
            if inside and later:
                if inside[-1] <= through:
                    days.append(inside[-1])
            elif end < through:
                pending.append(end)
    return days, pending


def replay(
    movements: Iterable[Movement],
    quotes: dict[date, Decimal],
    through: date,
    *,
    product: str,
    come_cotas: bool = True,
    days: Iterable[date] = (),
    strict: bool = False,
    exact: Iterable[int] = (),
    checked_from: date | None = None,
    regime: str | None = None,
) -> FundLedger:
    """Lots, come-cotas and redemptions up to ``through``; holdings on ``days``.

    ``regime`` is the fund's tax table, for every lot: a fund's comes from
    its registry, not from what each application saved. Pension plans leave
    it out: there each contribution keeps the table chosen.

    Reading never fails: a redemption above what is held takes it all. Saving
    a movement checks it exactly (``exact``) and the redemptions from its day
    on (``checked_from``; every one with ``strict``), which may exceed only by
    what come-cotas took: a full redemption saved before CVM's quotas arrived
    counted quotas that come-cotas took later."""
    exact = set(exact)
    if strict:
        checked_from = date.min
    with localcontext() as ctx:
        ctx.prec = 50
        ledger = FundLedger()
        items = sorted(
            (m for m in movements if m.deleted_at is None and m.movement_date <= through),
            key=lambda m: (m.movement_date, m.movement_type != "subscription", m.id or 0),
        )
        if not items:
            return ledger
        first = items[0].movement_date
        charged: list[date] = []
        if product == "fund" and come_cotas:
            charged, ledger.pending_come_cotas = come_cotas_days(quotes, first, through)
        # Movements first on a day; come-cotas closes the day.
        timeline = [(m.movement_date, 0, m.id or 0, m) for m in items] + [(day, 1, 0, None) for day in charged]
        timeline.sort(key=lambda row: row[:3])
        cursor = 0
        wanted = sorted(set(days))

        def advance(limit: date) -> None:
            nonlocal cursor
            while cursor < len(timeline) and timeline[cursor][0] <= limit:
                day, kind, _, movement = timeline[cursor]
                cursor += 1
                if kind == 1:
                    _charge(ledger, day, quotes[day])
                elif movement.movement_type == "subscription":
                    _subscribe(ledger, movement, product, regime)
                elif movement.movement_type == "redemption":
                    checked = checked_from is not None and movement.movement_date >= checked_from
                    _redeem(
                        ledger, movement, product, "exact" if movement.id in exact else "checked" if checked else None
                    )
                else:
                    raise FundLedgerError("Tipo de movimentação não suportado.")

        for day in wanted:
            advance(day)
            ledger.snapshots[day] = Snapshot(ledger.quantity, ledger.cost)
        advance(through)
        return ledger


def _subscribe(ledger: FundLedger, movement: Movement, product: str, regime: str | None = None) -> None:
    regime = regime or movement.tax_regime or ("regressive" if product == "pension" else "long_term")
    lot = Lot(
        movement=movement,
        regime=regime,
        plan=movement.pension_plan,
        quantity=movement.quantity,
        cost=amount_of(movement),
        base_quota=movement.unit_price,
    )
    ledger.lots.setdefault(
        plan_key(movement.portfolio_id, movement.investment_account_id, lot.plan, regime), []
    ).append(lot)
    ledger.purchases += lot.cost


def _charge(ledger: FundLedger, day: date, quota: Decimal) -> None:
    for lots in ledger.lots.values():
        for lot in lots:
            rate = COME_COTAS.get(lot.regime)
            if rate is None or lot.quantity <= 0 or lot.day >= day or quota <= lot.base_quota:
                continue
            per_quota = rate * (quota - lot.base_quota)
            amount = per_quota * lot.quantity
            cancelled = amount / quota
            lot.quantity -= cancelled
            lot.prepaid += per_quota
            lot.base_quota = quota
            lot.withheld += amount
            lot.cancelled += cancelled
            event = ComeCotas(day=day, quota=quota, rate=rate, quantity=cancelled, amount=amount)
            lot.come_cotas.append(event)
            ledger.come_cotas.append((lot, event))


def plan_key(portfolio_id: int, account_id: int, plan: str | None, regime: str | None) -> tuple:
    """A pension plan is its platform, PGBL or VGBL and its table: a
    redemption leaves only it. A fund's lots share one key per platform."""
    return (portfolio_id, account_id, plan, regime if plan else None)


def plan_lots(
    ledger: FundLedger, portfolio_id: int, account_id: int, plan: str | None, regime: str | None
) -> list[Lot]:
    """Open lots of a plan, oldest first. A pension redemption saved without
    the table takes from every table of its PGBL or VGBL."""
    if plan and regime is None:
        lots = [
            lot for key, items in ledger.lots.items() if key[:3] == (portfolio_id, account_id, plan) for lot in items
        ]
    else:
        lots = ledger.lots.get(plan_key(portfolio_id, account_id, plan, regime), [])
    return sorted((lot for lot in lots if lot.quantity > 0), key=lambda lot: (lot.day, lot.movement.id or 0))


def available(
    ledger: FundLedger, portfolio_id: int, account_id: int, plan: str | None, regime: str | None = None
) -> Decimal:
    return sum((lot.quantity for lot in plan_lots(ledger, portfolio_id, account_id, plan, regime)), ZERO)


def redemption_estimate(
    ledger: FundLedger,
    portfolio_id: int,
    account_id: int,
    plan: str | None,
    regime: str | None,
    quantity: Decimal,
    quota: Decimal,
    day: date,
    product: str,
) -> tuple[Decimal, Decimal]:
    """Income tax and IOF on redeeming ``quantity`` quotas of a plan at
    ``quota`` on ``day``, oldest lots first, as the redemption takes them."""
    left, tax, iof = quantity, ZERO, ZERO
    for lot in plan_lots(ledger, portfolio_id, account_id, plan, regime):
        if left <= 0:
            break
        take = min(left, lot.quantity)
        figures = estimate(lot, take, lot.cost * take / lot.quantity, quota, day, product)
        tax += figures.tax
        iof += figures.iof
        left -= take
    return tax, iof


def _units(value: Decimal) -> str:
    text = f"{value.quantize(Decimal('0.000001')).normalize():,f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _redeem(ledger: FundLedger, movement: Movement, product: str, check: str | None = None) -> None:
    plan_args = (
        movement.portfolio_id,
        movement.investment_account_id,
        movement.pension_plan,
        movement.tax_regime if movement.pension_plan else None,
    )
    lots = plan_lots(ledger, *plan_args)
    held = sum((lot.quantity for lot in lots), ZERO)
    wanted, excess = movement.quantity, ZERO
    # Come-cotas exists only in funds, which have one key per platform.
    taken = sum((event.quantity for lot in ledger.lots.get(plan_key(*plan_args), []) for event in lot.come_cotas), ZERO)
    if wanted - held > TOLERANCE:
        if check is None or check == "checked" and wanted - held <= taken + TOLERANCE:
            ledger.clamped.append(movement)
            wanted, excess = held, wanted - held
        else:
            name = " ".join(filter(None, [movement.pension_plan, regime_label(movement.tax_regime)]))
            plan = f" do plano {name}" if movement.pension_plan else ""
            raise FundLedgerError(
                f"O resgate de {_units(wanted)} cotas em {movement.movement_date:%d/%m/%Y} "
                f"excede as {_units(held)} cotas{plan} que havia nesta plataforma e portfólio nessa data. "
                "Confira a data, o valor e as aplicações anteriores."
            )
    left, gross, cost, tax, iof, withheld, cancelled = min(wanted, held), ZERO, ZERO, ZERO, ZERO, ZERO, ZERO
    for lot in lots:
        if left <= 0:
            break
        take = lot.quantity if left >= lot.quantity or lot.quantity - left <= TOLERANCE else left
        share = None if take == lot.quantity else take / lot.quantity
        part_cost = lot.cost if share is None else lot.cost * share
        part_withheld = lot.withheld if share is None else lot.withheld * share
        part_cancelled = lot.cancelled if share is None else lot.cancelled * share
        figures = estimate(lot, take, part_cost, movement.unit_price, movement.movement_date, product)
        gross += figures.gross
        cost += part_cost
        withheld += part_withheld
        cancelled += part_cancelled
        tax += figures.tax
        iof += figures.iof
        lot.quantity -= take
        lot.cost -= part_cost
        lot.withheld -= part_withheld
        lot.cancelled -= part_cancelled
        if lot.quantity <= 0:
            lot.quantity, lot.cost, lot.withheld, lot.cancelled = ZERO, ZERO, ZERO, ZERO
        left -= take
    # The amount saved prevails. Beyond the quotas left, it already has in it
    # quotas the calculated come-cotas cancelled: that part was not withheld,
    # and adding it to the result would count it twice.
    back = min(excess, cancelled)
    undone = withheld * back / cancelled if back > 0 else ZERO
    # The amount redeemed is the movement's, whatever rounding the lots took.
    redemption = Redemption(
        movement=movement,
        quantity=movement.quantity,
        gross=amount_of(movement),
        cost=cost,
        tax=tax,
        iof=iof,
        withheld=withheld - undone,
        undone=undone,
        restored=back * movement.unit_price,
    )
    ledger.redemptions.append(redemption)
    ledger.sales += redemption.gross
    ledger.realized += redemption.result


def regime_label(regime: str | None) -> str | None:
    return REGIME_NAMES.get(regime or "")


def rate_text(rate: Decimal) -> str:
    return percent(rate)
