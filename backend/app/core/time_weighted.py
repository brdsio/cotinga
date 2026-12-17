"""Time-weighted return: what the investment itself returned, whatever money
came in or went out and when.

The days chain, as the Resumo's quota (``investments.evolution``): each day's
gain is ``value − previous value − purchases + sales + distributions`` over
``previous value + purchases − distributions``. Money put in during the day is
at work from its own price, so an application or a redemption never moves the
return by itself; a distribution leaves before the day starts.

Assets bought at the very value they are marked at (a bank title's curve, a
fund's quota of the day) earn nothing on the day of the purchase: that money
(``idle``, or every purchase with ``at_value``) joins the base the next day,
so it does not dilute what the money already there earned. Anything bought
at another price (a stock during the session, Tesouro at the buy price
marked at the sell price) is at work from its price: the difference is its
own gain or loss, not the money already there's.

Days must be consecutive sessions (or business days) from the first flow on,
with each value taken after that day's flows: with gaps, money applied in
between would count as at work over the whole gap.

``net`` takes the tax a redemption made final (``kept``: IR, IOF, the
come-cotas of the quotas redeemed) as a loss of that day, so the return
matches a result after tax; without it, the return is before tax, as the
quota.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlmodel import Session

ZERO = Decimal("0")
ONE = Decimal("1")

# One investment's time-weighted return, before and after tax, from its first
# operation (``investments.evolution.instrument_returns``): (db, user,
# instrument, portfolio, account, today). The details pages take it from the
# routes, which sit above every asset class.
InstrumentReturns = Callable[
    [Session, int, int, "int | None", "int | None", "date | None"], tuple["Decimal | None", "Decimal | None"]
]


@dataclass(frozen=True)
class Step:
    """One day: the value at its end, after the day's flows, and the flows."""

    value: Decimal
    purchases: Decimal = ZERO
    sales: Decimal = ZERO
    distributions: Decimal = ZERO
    kept: Decimal = ZERO
    # The part of ``purchases`` made at the day's own value.
    idle: Decimal = ZERO


def chain(steps: Iterable[Step], *, net: bool = False, at_value: bool = False) -> Iterator[tuple[Decimal, bool]]:
    """The accumulated factor after each step (1 before any money), and
    whether any money was at work so far."""
    factor, previous, worked = ONE, ZERO, False
    for step in steps:
        idle = step.purchases if at_value else step.idle
        base = previous - step.distributions + step.purchases - idle
        gain = step.value - previous - step.purchases + step.sales + step.distributions
        if net:
            gain -= step.kept
        # Nothing at work (before the first purchase, after the last sale, a
        # distribution after selling out): the day belongs to no capital.
        if base > 0:
            factor *= ONE + gain / base
            worked = True
        previous = step.value
        yield factor, worked


def chained_return(steps: Iterable[Step], *, net: bool = False, at_value: bool = False) -> Decimal | None:
    """The chained return over ``steps`` (0.142 for 14,2%), or None when no
    money was ever at work."""
    last = deque(chain(steps, net=net, at_value=at_value), maxlen=1)
    factor, worked = last[0] if last else (ONE, False)
    return factor - ONE if worked else None
