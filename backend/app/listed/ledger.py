"""Replay the ledger in trading-date units. No float arithmetic or inferred payments.

Cash credits follow the product booking convention; Yahoo declarations without a
payment date are booked on ex-date and do not establish bank settlement.
An ex-date cutoff does not invent a calendar-derived date-com: trades strictly
before ex-date are eligible; explicit eligibility dates include that day's trades.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal, localcontext

from ..models import CorporateAction, Movement

ZERO = Decimal("0")
ONE = Decimal("1")
QUANTITY_EVENTS = {"split", "reverse_split", "stock_bonus"}


class LedgerError(ValueError):
    pass


class ShortSaleRequired(LedgerError):
    """A sale goes below zero without the investor confirming a short sale.

    ``available`` is what was held at that date, so the client can say how
    much of the sale would open a short position; ``quantity`` and ``day``
    are the sale's.
    """

    def __init__(
        self, message: str, available: Decimal | None = None, quantity: Decimal | None = None, day: date | None = None
    ) -> None:
        super().__init__(message)
        self.available, self.quantity, self.day = available, quantity, day


@dataclass
class Holding:
    """Average-cost holding; quantity < 0 is a short position.

    ``cost`` is signed: the cost of long units, or minus the net proceeds of
    the short units still open. Market value minus cost is the open result
    in both directions.
    """

    quantity: Decimal = ZERO
    cost: Decimal = ZERO
    purchases: Decimal = ZERO
    sales: Decimal = ZERO
    realized: Decimal = ZERO


def _units(value: Decimal) -> str:
    return f"{value.normalize():,f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _share(total: Decimal, part: Decimal, whole: Decimal) -> Decimal:
    return total if part == whole else total * part / whole


def _buy(holding: Holding, item: Movement) -> None:
    """A purchase first covers an open short (realizing it), then adds long units."""
    paid = item.quantity * item.unit_price + item.fees
    holding.purchases += paid
    remaining, remaining_paid = item.quantity, paid
    if holding.quantity < 0:
        cover = min(item.quantity, -holding.quantity)
        released = _share(holding.cost, cover, -holding.quantity)  # minus the proceeds
        cover_paid = _share(paid, cover, item.quantity)
        holding.realized += -released - cover_paid
        holding.quantity += cover
        holding.cost -= released
        remaining, remaining_paid = remaining - cover, remaining_paid - cover_paid
    if remaining > 0:
        holding.quantity += remaining
        holding.cost += remaining_paid


def _sell(holding: Holding, item: Movement) -> bool:
    """A sale first closes long units (realizing them); the rest opens a confirmed short.

    Returns whether the sale went beyond the long units it found.
    """
    received = item.quantity * item.unit_price - item.fees
    holding.sales += received
    remaining, remaining_received = item.quantity, received
    available = max(holding.quantity, ZERO)
    if holding.quantity > 0:
        close = min(item.quantity, holding.quantity)
        removed = _share(holding.cost, close, holding.quantity)
        close_received = _share(received, close, item.quantity)
        holding.realized += close_received - removed
        holding.quantity -= close
        holding.cost -= removed
        remaining, remaining_received = remaining - close, remaining_received - close_received
    if remaining > 0:
        if not item.short_sale:
            had = "nenhuma unidade" if available == 0 else f"{_units(available)} unidades"
            raise ShortSaleRequired(
                f"A venda de {_units(item.quantity)} unidades em {item.movement_date:%d/%m/%Y} excede o que havia "
                f"nesta plataforma e portfólio nessa data: {had}. Confira a data e as compras anteriores, "
                f"ou confirme que é uma venda a descoberto.",
                available,
                item.quantity,
                item.movement_date,
            )
        holding.quantity -= remaining
        holding.cost -= remaining_received
    return remaining > 0


def event_factor(action: CorporateAction) -> Decimal:
    if action.target_instrument_id not in (None, action.instrument_id):
        raise LedgerError("Evento com troca de instrumento exige tratamento específico.")
    if (
        not action.ratio_numerator
        or not action.ratio_denominator
        or action.ratio_numerator <= 0
        or action.ratio_denominator <= 0
    ):
        raise LedgerError("Evento de quantidade sem proporção válida.")
    # Ratios represent final units / initial units, including a stock bonus.
    return action.ratio_numerator / action.ratio_denominator


def quantity_factor(actions: list[CorporateAction], after: date, through: date) -> Decimal:
    # Called once per price point: filter before sorting (most events are
    # distributions, and most days have no quantity event ahead).
    events = [
        action
        for action in actions
        if action.event_type in QUANTITY_EVENTS and action.effective_date and after < action.effective_date <= through
    ]
    if not events:
        return ONE
    with localcontext() as ctx:
        ctx.prec = 50
        factor = ONE
        for action in sorted(events, key=lambda item: (item.effective_date, item.id or 0)):
            factor *= event_factor(action)
        return +factor


class QuantityFactors:
    """``quantity_factor`` over one instrument's events, for many dates.

    The factor depends only on which events fall in (after, through]: one
    product per such set, instead of one filter, sort and product per close.
    """

    def __init__(self, actions: list[CorporateAction]):
        self.actions = [a for a in actions if a.event_type in QUANTITY_EVENTS and a.effective_date]
        self._dates = sorted(a.effective_date for a in self.actions)
        self._known: dict[tuple[int, int], Decimal] = {}

    def __call__(self, after: date, through: date) -> Decimal:
        key = (bisect_right(self._dates, after), bisect_right(self._dates, through))
        if key[0] >= key[1]:
            return ONE
        if key not in self._known:
            self._known[key] = quantity_factor(self.actions, after, through)
        return self._known[key]


def units_today(quantity: Decimal, actions: list[CorporateAction], after: date, through: date) -> Decimal:
    """The whole units a quantity became, event by event, as ``replay_dates`` does.

    A bonus of 10% on 335 units leaves 368, not 368.5: custody drops the
    fraction at each event. The price factor stays exact (``quantity_factor``).
    """
    with localcontext() as ctx:
        ctx.prec = 50
        for action in sorted(actions, key=lambda item: (item.effective_date or date.max, item.id or 0)):
            if (
                action.event_type in QUANTITY_EVENTS
                and action.effective_date
                and after < action.effective_date <= through
            ):
                quantity = (quantity * event_factor(action)).to_integral_value(rounding=ROUND_DOWN)
        return quantity


def distribution_units_date(action: CorporateAction) -> date | None:
    """Last day whose quantity events shape the eligible units of a distribution.

    Mirrors ``eligibility``: an explicit eligibility date includes that day's
    events; an ex-date counts only events strictly before it.
    """
    if action.eligibility_date:
        return action.eligibility_date
    if action.ex_date:
        return action.ex_date - timedelta(days=1)
    return None


def source_amount_per_share(action: CorporateAction, actions: list[CorporateAction]) -> Decimal | None:
    """Amount per unit held when the distribution was declared.

    Yahoo publishes past dividends in the units of the day it was queried, the
    same basis as its closes (see ``normalized_price``): a 10:1 split after the
    ex-date divides the old dividend by 10. Only Yahoo's own splits enter that
    adjustment, up to the last time the event was refreshed, even those B3's
    own event supersedes: they are Yahoo's basis (pass the superseded events).
    Amounts confirmed by official documents are their own events, in the
    units of the day.
    """
    amount = action.amount_per_share
    if amount is None or action.source != "yahoo" or action.event_type != "cash_distribution":
        return amount
    units_date = distribution_units_date(action)
    if units_date is None:
        return amount
    basis = action.updated_at.date() if action.updated_at else date.today()
    with localcontext() as ctx:
        ctx.prec = 50
        factor = ONE
        for item in actions:
            if (
                item.source == "yahoo"
                and item.event_type in {"split", "reverse_split"}
                and item.effective_date
                and item.status != "retired"
                and units_date < item.effective_date <= basis
            ):
                factor *= event_factor(item)
        return +(amount * factor)


def replay(trades: list[Movement], actions: list[CorporateAction], through: date) -> dict[tuple[int, int], Holding]:
    """Events apply before trades on their effective day; same-day trades use new units.

    Average cost is held per portfolio/custody account, so components reconcile and
    sales cannot consume another account's assets. Costs include purchase fees;
    net sales exclude sale fees. Full disposal explicitly resets cost to zero.
    """
    return replay_dates(trades, actions, [through])[0]


def replay_dates(
    trades: list[Movement],
    actions: list[CorporateAction],
    days: list[date],
    *,
    closed_trade_ids: set[int] | None = None,
    short_trade_ids: set[int] | None = None,
):
    """One ordered pass serves every daily snapshot; no per-day database queries."""
    with localcontext() as ctx:
        ctx.prec = 50
        groups: dict[tuple[int, int], Holding] = {}
        if not days:
            return groups, {}
        through = max(days)
        timeline = [
            (t.movement_date, 1, t.id or 0, t) for t in trades if t.deleted_at is None and t.movement_date <= through
        ]
        timeline += [
            (a.effective_date, 0, a.id or 0, a)
            for a in actions
            if a.event_type in QUANTITY_EVENTS and a.effective_date and a.effective_date <= through
        ]
        timeline.sort(key=lambda row: row[:3])
        cursor, snapshots, snapshot = 0, {}, None
        for day in sorted(set(days)):
            # Most days have no trade or event: they share the previous
            # snapshot (callers only read them) instead of summing again.
            changed = snapshot is None
            while cursor < len(timeline) and timeline[cursor][0] <= day:
                changed = True
                _, kind, _, item = timeline[cursor]
                cursor += 1
                if kind == 0:
                    factor = event_factor(item)
                    # B3 custody holds whole units: fractions left by a bonus or
                    # reverse split are auctioned and paid in cash, not kept.
                    # That cash is not invented here; cost stays with the units.
                    for holding in groups.values():
                        holding.quantity = (holding.quantity * factor).to_integral_value(rounding=ROUND_DOWN)
                    continue
                holding = groups.setdefault((item.portfolio_id, item.investment_account_id), Holding())
                if item.movement_type == "buy":
                    _buy(holding, item)
                elif item.movement_type == "sell":
                    if _sell(holding, item) and short_trade_ids is not None:
                        short_trade_ids.add(item.id)
                else:
                    raise LedgerError("Tipo de operação não suportado.")
                if closed_trade_ids is not None and all(h.quantity == ZERO for h in groups.values()):
                    closed_trade_ids.add(item.id)
            if changed:
                snapshot = aggregate(groups)
            snapshots[day] = snapshot
        return groups, snapshots


def aggregate(groups: dict[tuple[int, int], Holding]) -> Holding:
    with localcontext() as ctx:
        ctx.prec = 50
        return Holding(
            **{
                name: sum((getattr(item, name) for item in groups.values()), ZERO)
                for name in Holding.__dataclass_fields__
            }
        )


def eligibility(
    trades: list[Movement], actions: list[CorporateAction], action: CorporateAction
) -> dict[tuple[int, int], Holding] | None:
    cutoff = action.eligibility_date or action.ex_date
    if cutoff and cutoff > date.today():
        return None  # Future eligibility is not an acquired right.
    # Only quantity events change the units: the replay skips the rest, and
    # an instrument has far more distributions than splits.
    actions = [a for a in actions if a.event_type in QUANTITY_EVENTS]
    if action.eligibility_date:
        return replay(trades, actions, action.eligibility_date)
    if action.ex_date:
        # Replay strictly before ex-date, including quantity events strictly before it.
        return replay(
            [t for t in trades if t.movement_date < action.ex_date],
            [a for a in actions if a.effective_date and a.effective_date < action.ex_date],
            action.ex_date,
        )
    return None


def normalized_price(
    price, actions: list[CorporateAction], through: date, factor: Callable[[date, date], Decimal] | None = None
) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """Return current-unit close, trade-date close and future unit factor.

    Yahoo quote.close is already split-adjusted (not dividend adjusted). Never
    divide it by splits twice. Cached bars keep their adjustment horizon; later
    splits normalize old cached bars without mutating the original source value.
    Unknown legacy units cannot safely be used across quantity events.
    ``factor`` stands for ``quantity_factor`` over the same ``actions`` (a
    ``QuantityFactors`` when there are many closes).
    """
    factor = factor or (lambda after, until: quantity_factor(actions, after, until))
    with localcontext() as ctx:
        ctx.prec = 50
        future = factor(price.trading_date, through)
        if price.adjustment_basis == "split_adjusted" and price.basis_date:
            source_factor = factor(price.trading_date, price.basis_date)
            # Yahoo supplies splits, not arbitrary bonus/tax basis rules.
            if any(
                a.event_type == "stock_bonus"
                and a.effective_date
                and price.trading_date < a.effective_date <= price.basis_date
                for a in actions
            ):
                return None, None, future
            historical = price.close * source_factor
        elif price.adjustment_basis == "unadjusted" or future == ONE:
            historical = price.close
        else:
            return None, None, future
        return historical / future, historical, future
