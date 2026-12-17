"""Daily evolution of a portfolio: invested capital, market value and a quota.

Each session from the first trade on gets:
- ``invested``: the cost of the units still held (the wallet's "Valor
  investido"), so it steps up on a purchase and down by the cost of what is
  sold.
- ``market_value``: the units of that day times that day's close (MTM). A day
  without a close carries the last one, in today's units, so a split in
  between does not double the value. Before any close, the purchase price is
  the mark.
- ``applied``: the money put in and not taken out yet: purchases minus
  sales, distributions and come-cotas, summed from the first trade. It
  falls with the market value on an ex-date and rises with it when the
  distribution buys more units, so the distance between the two is the
  ``result`` and a distribution reinvested is not new money.
- ``quota``: starts at 1 and moves only with the market, like a fund's quota.
  The day's gain is ``value − previous value − purchases + sales +
  distributions``, over ``previous value + purchases − distributions``:
  money put in during the day is at work from its purchase price, so a
  purchase or a sale never moves the quota by itself. Funds and bank-issued
  titles are bought at the very value they are marked at (the day's quota,
  the day's curve): that money joins the base the next day and does not
  dilute the day's return. The chaining is ``time_weighted``'s, which also gives
  one investment's return alone (``instrument_returns``). Distributions count on
  the ex-date, the day the price drops by them: a 20% yield is a 20% drop
  that day, and counting the cash only at payment would show a loss on the
  ex-date and a gain weeks later. They leave the portfolio before that
  session opens (the stock trades without them), so they are not at work
  that day: the quota of a single stock is its adjusted-price return, the
  same as Economática's or Yahoo's (close ex over close cum minus the
  distribution). A distribution whose payment is still ahead counts as
  receivable, with the units held at the ex-date; a recorded receipt
  (automatic or corrected by hand) counts with its own amount.

Funds and pension plans enter by their quotas (CVM): the quotas held each
day, after come-cotas, times the day's quota. Come-cotas is income tax
withheld in quotas: it leaves the portfolio like a sale (``taxes``), so the
quota follows the fund's own quota. A redemption is a sale at its gross
amount; the tax it makes final (IR and IOF withheld, and the come-cotas of
the quotas redeemed) comes off the result that day (``redemption_taxes``),
not off the quota, so the result adds up with the wallet and Encerrados.

Instruments in another currency are left out: there is no exchange rate yet.

This is a read: nothing is written. Credits are recognized by the syncs and
the worker, when the events change; a distribution past its payment date
that no credit has booked yet counts like a receivable, from the events.
So the page never waits for the write lock of a running sync.

``evolution_for`` keeps the last result per user and portfolio and reuses
it while nothing it depends on has changed (``evolution_version``): a
screen refresh costs a few aggregate queries, not the whole calculation.
"""

from __future__ import annotations

import calendar
import threading
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlmodel import Session, select

from ..core.decimals import financial_precision
from ..core.time_weighted import Step, chain, chained_return
from ..listed.analytics import recognition_values
from ..listed.ledger import (
    QuantityFactors,
    eligibility,
    normalized_price,
    replay_dates,
    source_amount_per_share,
)
from ..market.calendar import B3
from ..models import (
    BANK_MARKET,
    BOND_MARKET,
    DEBENTURE_MARKET,
    FUND_MARKET,
    SECURITIZED_MARKET,
    BenchmarkQuote,
    CorporateAction,
    CorporateActionCredit,
    CurrentQuote,
    DailyPrice,
    FundTaxRegime,
    Instrument,
    Movement,
    Portfolio,
)
from ..schemas import PortfolioEvolutionPoint, PortfolioEvolutionResponse

ZERO = Decimal("0")
ONE = Decimal("1")
# The quota is carried in full precision; 12 places are enough to show it.
QUOTA_PLACES = Decimal("1e-12")


class PortfolioNotFound(LookupError):
    pass


def _sessions(first: date, today: date) -> list[date]:
    days, day = [], first
    while day <= today:
        if B3.is_session(day):
            days.append(day)
        day += timedelta(days=1)
    return days


def latest_price_day(db: Session, instrument_ids: set[int], today: date) -> date | None:
    """The latest day any of these instruments has a price: a close, a
    quota, a Tesouro price, or today's quote. None without any."""
    if not instrument_ids:
        return None
    quoted = db.exec(
        select(CurrentQuote.quoted_at).where(
            CurrentQuote.instrument_id.in_(instrument_ids), CurrentQuote.currency == "BRL"
        )
    ).all()
    if any(moment.date() == today for moment in quoted):
        return today
    return db.exec(
        select(func.max(DailyPrice.trading_date)).where(
            DailyPrice.instrument_id.in_(instrument_ids), DailyPrice.trading_date <= today
        )
    ).one()


@financial_precision()
def portfolio_evolution(
    db: Session, user_id: int, portfolio_id: int | None = None, today: date | None = None
) -> PortfolioEvolutionResponse:
    return _evolution(db, user_id, portfolio_id, today)[0]


@financial_precision()
def instrument_returns(
    db: Session,
    user_id: int,
    instrument_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    today: date | None = None,
) -> tuple[Decimal | None, Decimal | None]:
    """One investment's time-weighted return since its first operation, the
    Resumo's quota of it alone: before and after the tax its redemptions
    made final. None when it cannot be valued (another currency, no money
    ever at work)."""
    try:
        return group_returns(db, user_id, {instrument_id}, portfolio_id, investment_account_id, today)
    except PortfolioNotFound:
        return None, None


@financial_precision()
def group_returns(
    db: Session,
    user_id: int,
    instrument_ids: Iterable[int],
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    today: date | None = None,
) -> tuple[Decimal | None, Decimal | None]:
    """The time-weighted return of a group of investments together (the
    ones a summary strip adds up), before and after the tax their
    redemptions made final: the Resumo's quota of them alone."""
    ids = set(instrument_ids)
    if not ids:
        return None, None
    _, steps = _evolution(db, user_id, portfolio_id, today, ids, investment_account_id)
    return chained_return(steps), chained_return(steps, net=True)


def _evolution(
    db: Session,
    user_id: int,
    portfolio_id: int | None = None,
    today: date | None = None,
    instrument_ids: set[int] | None = None,
    investment_account_id: int | None = None,
) -> tuple[PortfolioEvolutionResponse, list[Step]]:
    today = today or date.today()
    portfolios = set(db.exec(select(Portfolio.id).where(Portfolio.user_id == user_id)).all())
    if portfolio_id is not None:
        if portfolio_id not in portfolios:
            raise PortfolioNotFound("Portfólio não encontrado.")
        portfolios = {portfolio_id}
    query = select(Movement).where(
        Movement.user_id == user_id,
        Movement.portfolio_id.in_(portfolios),
        Movement.deleted_at.is_(None),
        Movement.movement_date <= today,
    )
    if instrument_ids is not None:
        query = query.where(Movement.instrument_id.in_(instrument_ids))
    if investment_account_id is not None:
        query = query.where(Movement.investment_account_id == investment_account_id)
    trades = list(db.exec(query).all())
    limitations: list[str] = []
    grouped: dict[int, list[Movement]] = defaultdict(list)
    for trade in trades:
        grouped[trade.instrument_id].append(trade)
    instruments = {i.id: i for i in db.exec(select(Instrument).where(Instrument.id.in_(set(grouped)))).all()}
    foreign = sorted(instruments[i].ticker for i in grouped if instruments[i].currency != "BRL")
    if foreign:
        limitations.append(f"Fora do cálculo por estarem em outra moeda, sem conversão cambial: {', '.join(foreign)}.")
    grouped = {i: items for i, items in grouped.items() if instruments[i].currency == "BRL"}
    funds = {i: items for i, items in grouped.items() if instruments[i].market == FUND_MARKET}
    bonds = {i: items for i, items in grouped.items() if instruments[i].market == BOND_MARKET}
    banks = {i: items for i, items in grouped.items() if instruments[i].market == BANK_MARKET}
    debts = {
        i: items for i, items in grouped.items() if instruments[i].market in (DEBENTURE_MARKET, SECURITIZED_MARKET)
    }
    grouped = {
        i: items
        for i, items in grouped.items()
        if instruments[i].market not in (FUND_MARKET, BOND_MARKET, BANK_MARKET, DEBENTURE_MARKET, SECURITIZED_MARKET)
    }
    if not grouped and not funds and not bonds and not banks and not debts:
        return PortfolioEvolutionResponse(
            portfolio_id=portfolio_id, through=today, points=[], limitations=limitations
        ), []

    # Every event of these instruments (superseded ones too, for Yahoo's
    # units) in one query, not three per instrument.
    basis_of: dict[int, list[CorporateAction]] = defaultdict(list)
    for action in db.exec(
        select(CorporateAction).where(CorporateAction.instrument_id.in_(set(grouped))).order_by(CorporateAction.id)
    ).all():
        basis_of[action.instrument_id].append(action)
    actions_of = {i: [a for a in basis_of[i] if a.status == "active"] for i in grouped}
    credit_query = (
        select(CorporateActionCredit, CorporateAction)
        .join(CorporateAction, CorporateAction.id == CorporateActionCredit.corporate_action_id)
        .where(
            CorporateActionCredit.portfolio_id.in_(portfolios),
            CorporateAction.instrument_id.in_(set(grouped)),
            CorporateActionCredit.reconciliation_status != "automatic_pending",
        )
    )
    if investment_account_id is not None:
        credit_query = credit_query.where(CorporateActionCredit.investment_account_id == investment_account_id)
    credits = db.exec(credit_query).all()
    distributions: dict[date, Decimal] = defaultdict(lambda: ZERO)
    booked: set[tuple[int, int, int]] = set()
    # A receipt corrected by hand on an event an official document later
    # superseded stands for its day: the official event adds nothing there.
    corrected: set[tuple[date, int, int]] = set()
    for credit, action in credits:
        day = action.ex_date or credit.credited_date
        if day <= today:
            distributions[day] += credit.amount
            booked.add((action.id, credit.portfolio_id, credit.investment_account_id))
        if (
            action.status != "active"
            and action.ex_date
            and credit.reconciliation_status not in {"automatic", "automatic_pending"}
        ):
            corrected.add((action.ex_date, credit.portfolio_id, credit.investment_account_id))
    # Owed but not booked: a payment still ahead, or one the syncs have not
    # credited yet. Valued from the units held at the ex-date.
    unvalued: set[str] = set()
    for instrument_id, items in grouped.items():
        actions, basis = actions_of[instrument_id], basis_of[instrument_id]
        moves = QuantityFactors(actions).actions  # What eligibility replays.
        for action in actions:
            if action.event_type != "cash_distribution" or not action.ex_date or action.ex_date > today:
                continue
            if action.currency != instruments[instrument_id].currency:
                continue
            booking = action.payment_date or action.ex_date
            for scope, holding in (eligibility(items, moves, action) or {}).items():
                if (action.id, *scope) in booked or (action.ex_date, *scope) in corrected or holding.quantity <= 0:
                    continue
                values, _ = recognition_values(
                    action, holding.quantity, max(booking, today), source_amount_per_share(action, basis)
                )
                if values is None:
                    unvalued.add(instruments[instrument_id].ticker)
                    continue
                distributions[action.ex_date] += values[2]
    if unvalued:
        limitations.append(
            f"Proventos a receber sem valor líquido conhecido ficaram fora do cálculo: {', '.join(sorted(unvalued))}."
        )

    every = [*grouped.values(), *funds.values(), *bonds.values(), *banks.values(), *debts.values()]
    first = min(t.movement_date for items in every for t in items)
    # The series ends on the latest day with a price, never on the calendar:
    # with the prices a month old, it says so until a round brings new ones.
    # An operation is a price of its own day. Bank titles alone have the
    # curve every day: they go to today.
    priced = {*grouped, *funds, *bonds, *debts}
    through = (
        max(
            latest_price_day(db, priced, today) or first,
            max(t.movement_date for items in every for t in items),
        )
        if priced
        else today
    )
    days = sorted(
        set(_sessions(first, through))
        | {t.movement_date for items in every for t in items}
        | {d for d in distributions if first <= d <= through}
    )

    # Per day: the cost and market value of every instrument, summed.
    invested: dict[date, Decimal] = defaultdict(lambda: ZERO)
    value: dict[date, Decimal] = defaultdict(lambda: ZERO)
    purchases: dict[date, Decimal] = defaultdict(lambda: ZERO)
    sales: dict[date, Decimal] = defaultdict(lambda: ZERO)
    taxes: dict[date, Decimal] = defaultdict(lambda: ZERO)
    redemption_taxes: dict[date, Decimal] = defaultdict(lambda: ZERO)
    unpriced: set[str] = set()
    for instrument_id, items in grouped.items():
        instrument = instruments[instrument_id]
        actions = actions_of[instrument_id]
        factors = QuantityFactors(actions)
        moves = factors.actions
        # Nothing is held before the first trade: those days add nothing.
        held = days[bisect_left(days, min(t.movement_date for t in items)) :]
        _, holdings = replay_dates(items, actions, held)
        # Marks in today's units: closes, and the trade price before any close.
        marks: dict[date, Decimal] = {}
        for trade in items:
            marks.setdefault(trade.movement_date, trade.unit_price / factors(trade.movement_date, today))
            amount = trade.quantity * trade.unit_price
            if trade.movement_type == "buy":
                purchases[trade.movement_date] += amount + trade.fees
            else:
                sales[trade.movement_date] += amount - trade.fees
        # Only the columns ``normalized_price`` reads, as plain rows: years of
        # closes per instrument, and the ORM layer costs more than the math.
        prices = (
            db.connection()
            .execute(
                select(
                    DailyPrice.trading_date, DailyPrice.close, DailyPrice.adjustment_basis, DailyPrice.basis_date
                ).where(
                    DailyPrice.instrument_id == instrument_id,
                    DailyPrice.trading_date >= first,
                    DailyPrice.trading_date <= today,
                )
            )
            .all()
        )
        for price in prices:
            if not moves:
                # No split or bonus: every close is already in today's units,
                # what ``normalized_price`` would return after its arithmetic.
                marks[price.trading_date] = price.close
                continue
            normalized, _, _ = normalized_price(price, moves, today, factors)
            if normalized is not None:
                marks[price.trading_date] = normalized
        quote = db.exec(select(CurrentQuote).where(CurrentQuote.instrument_id == instrument_id)).one_or_none()
        if quote and quote.quoted_at.date() == today and quote.currency == "BRL":
            marks[today] = quote.price
        mark_days = sorted(marks)
        cursor, mark = 0, None
        closes = {p.trading_date for p in prices}
        for day in held:
            while cursor < len(mark_days) and mark_days[cursor] <= day:
                mark = marks[mark_days[cursor]]
                cursor += 1
            holding = holdings[day]
            if not holding.quantity and not holding.cost:
                continue  # Sold out: nothing to add.
            invested[day] += holding.cost
            if holding.quantity and mark is not None:
                value[day] += holding.quantity * mark * factors(day, today)
        if not closes:
            unpriced.add(instrument.ticker)
    # A fund is bought at the day's quota and a bank-issued title at the
    # day's curve, the very value it is marked at: that money earns nothing
    # that day (``idle``). Stocks, Tesouro (bought at the buy price, marked
    # at the sell price) and corporate debt (bought at a market price, marked
    # on its curve) are at work from their price: the spread is theirs.
    idle: dict[date, Decimal] = defaultdict(lambda: ZERO)

    def bought_at_value(add, *args) -> None:
        before = dict(purchases)
        add(*args)
        for day, amount in purchases.items():
            idle[day] += amount - before.get(day, ZERO)

    bought_at_value(
        _add_funds,
        db,
        funds,
        instruments,
        days,
        today,
        invested,
        value,
        purchases,
        sales,
        taxes,
        redemption_taxes,
        unpriced,
    )
    _add_bonds(
        db,
        user_id,
        bonds,
        instruments,
        days,
        today,
        invested,
        value,
        purchases,
        sales,
        distributions,
        redemption_taxes,
        unpriced,
    )
    bought_at_value(
        _add_banks, db, banks, instruments, days, today, invested, value, purchases, sales, redemption_taxes
    )
    _add_debts(db, debts, instruments, days, today, invested, value, purchases, sales, distributions, redemption_taxes)
    if unpriced:
        limitations.append(
            f"Sem fechamentos importados, valorizados pelo preço da operação: {', '.join(sorted(unpriced))}."
        )

    # Come-cotas leaves like a sale; tax a redemption made final (``kept``)
    # is a loss of the result, not of the quota, which follows the funds'
    # own quotas (``time_weighted``).
    steps = [
        Step(
            value=value[day],
            purchases=purchases[day],
            sales=sales[day] + taxes[day],
            distributions=distributions[day],
            kept=redemption_taxes[day],
            idle=idle[day],
        )
        for day in days
    ]
    points: list[PortfolioEvolutionPoint] = []
    previous, total, applied = ZERO, ZERO, ZERO
    for day, step, (quota, _) in zip(days, steps, chain(steps), strict=False):
        bought, sold, paid, taxed, kept = purchases[day], sales[day], distributions[day], taxes[day], step.kept
        applied += bought - sold - paid - taxed + kept
        total += value[day] - previous - bought + sold + paid + taxed - kept
        points.append(
            PortfolioEvolutionPoint(
                day=day,
                invested=invested[day],
                applied=applied,
                market_value=value[day],
                purchases=bought,
                sales=sold,
                distributions=paid,
                taxes=taxed,
                redemption_taxes=kept,
                result=total,
                quota=quota.quantize(QUOTA_PLACES),
            )
        )
        previous = value[day]
    return PortfolioEvolutionResponse(
        portfolio_id=portfolio_id, through=through, points=points, limitations=limitations
    ), steps


def _add_funds(
    db: Session,
    funds: dict[int, list[Movement]],
    instruments: dict[int, Instrument],
    days: list[date],
    today: date,
    invested,
    value,
    purchases,
    sales,
    taxes,
    redemption_taxes,
    unpriced: set[str],
) -> None:
    """Funds and pension plans: quotas held (after come-cotas) times the quota."""
    from ..funds.ledger import amount_of, replay
    from ..funds.services import entry_of, product_of, quotes_of, regime_of

    for instrument_id, items in funds.items():
        instrument = instruments[instrument_id]
        entry = entry_of(instrument)
        quotes = quotes_of(db, instrument_id, today)
        state = replay(
            items,
            quotes,
            today,
            product=product_of(instrument),
            come_cotas=entry.come_cotas,
            days=days,
            regime=regime_of(db, items[0].user_id, instrument),
        )
        marks = dict(quotes)
        for movement in items:
            # Before CVM's quotas arrive, the movement's own quota marks it.
            marks.setdefault(movement.movement_date, movement.unit_price)
            amount = amount_of(movement)
            if movement.movement_type == "subscription":
                purchases[movement.movement_date] += amount
            else:
                sales[movement.movement_date] += amount
        for redemption in state.redemptions:
            # IR and IOF withheld, and the come-cotas of the quotas redeemed:
            # what Encerrados takes from the result.
            movement = redemption.movement
            day, withheld = movement.movement_date, redemption.withheld + redemption.undone
            # Quotas redeemed beyond those come-cotas left come back first, at
            # the day's quota: they are not a gain of that day.
            taxes[day] -= redemption.restored
            redemption_taxes[day] += movement.withholding_tax + movement.iof + withheld - redemption.restored
        for _, event in state.come_cotas:
            # A fund's last quota of May may fall on a day without a B3
            # session (Corpus Christi): its value shows on the next one.
            at = bisect_left(days, event.day)
            if at < len(days):
                taxes[days[at]] += event.amount
        mark_days = sorted(marks)
        cursor, mark = 0, None
        for day in days:
            while cursor < len(mark_days) and mark_days[cursor] <= day:
                mark = marks[mark_days[cursor]]
                cursor += 1
            snapshot = state.snapshots[day]
            invested[day] += snapshot.cost
            if snapshot.quantity and mark is not None:
                value[day] += snapshot.quantity * mark
        if not quotes:
            unpriced.add(entry.short_name)


def _add_bonds(
    db: Session,
    user_id: int,
    bonds: dict[int, list[Movement]],
    instruments: dict[int, Instrument],
    days: list[date],
    today: date,
    invested,
    value,
    purchases,
    sales,
    distributions,
    redemption_taxes,
    unpriced: set[str],
) -> None:
    """Tesouro Direto: bonds held times the day's sell price. Coupons and
    installments are distributions on the payment day (the price drops by
    them that day); the maturity is a sale. IR, IOF and B3's custody fee
    withheld come off the result that day, not off the quota, as a fund
    redemption's tax: the result adds up with Encerrados."""
    if not bonds:
        return
    from ..government_bonds.services import bond_ledger, entry_of, prices_of, taxable_shares

    shares = taxable_shares(db, user_id, today)
    for instrument_id, items in bonds.items():
        instrument = instruments[instrument_id]
        prices = prices_of(db, instrument_id, today)
        state = bond_ledger(db, instrument, items, today, days=days, shares=shares)
        for day, flow in state.flows.items():
            # A payment on a day without a B3 session counts on the next one.
            at = bisect_left(days, day)
            if at >= len(days):
                continue
            target = days[at]
            purchases[target] += flow.purchases
            sales[target] += flow.sales
            distributions[target] += flow.distributions
            redemption_taxes[target] += flow.kept
        marks = dict(prices)
        for movement in items:
            # Before the Treasury's prices arrive, the trade's own price marks it.
            marks.setdefault(movement.movement_date, movement.unit_price)
        mark_days = sorted(marks)
        cursor, mark = 0, None
        for day in days:
            while cursor < len(mark_days) and mark_days[cursor] <= day:
                mark = marks[mark_days[cursor]]
                cursor += 1
            snapshot = state.snapshots.get(day)
            if snapshot is None:
                continue
            invested[day] += snapshot.cost
            if snapshot.quantity and mark is not None:
                value[day] += snapshot.quantity * mark
        if not prices:
            unpriced.add(entry_of(instrument).name)


PERIODS = ("1m", "6m", "12m", "ytd", "all")
PERIOD_MONTHS = {"1m": 1, "6m": 6, "12m": 12}


def period_start(through: date, period: str) -> date | None:
    """First day of the period ending on ``through``; None for all. The same
    rule as the screen's: the day ``months`` earlier, clamped to that
    month's end (31/03 minus one month is 28/02, not 03/03), plus one day."""
    if period == "all":
        return None
    if period == "ytd":
        return date(through.year, 1, 1)
    months = PERIOD_MONTHS[period]
    year, month = through.year, through.month - months
    while month <= 0:
        month, year = month + 12, year - 1
    return date(year, month, min(through.day, calendar.monthrange(year, month)[1])) + timedelta(days=1)


def period_slice(response: PortfolioEvolutionResponse, period: str) -> PortfolioEvolutionResponse:
    """The period's points and the one before them, the base the period is
    measured from (the screen reads the base as the point before the first
    of the period). ``since`` is the day the period starts; None for all."""
    points = response.points
    through = points[-1].day if points else response.through
    start = period_start(through, period)
    if start is None:
        return response
    index = bisect_left([point.day for point in points], start)
    return response.model_copy(update={"points": points[max(index - 1, 0) :], "since": start})


def evolution_version(db: Session, user_id: int, portfolio_id: int | None, today: date) -> tuple:
    """What the calculation depends on, as a few aggregates: trades (added,
    edited, deleted), closes, events, credits and quotes of the instruments
    traded. A result stays valid while this stays equal."""
    portfolios = select(Portfolio.id).where(Portfolio.user_id == user_id)
    if portfolio_id is not None:
        portfolios = portfolios.where(Portfolio.id == portfolio_id)
    instruments = select(Movement.instrument_id).where(Movement.user_id == user_id).distinct()
    trades = db.exec(
        select(
            func.count(Movement.id), func.max(Movement.id), func.sum(Movement.version), func.count(Movement.deleted_at)
        ).where(Movement.user_id == user_id, Movement.portfolio_id.in_(portfolios))
    ).one()
    prices = db.exec(
        select(func.count(DailyPrice.id), func.max(DailyPrice.updated_at), func.max(DailyPrice.id)).where(
            DailyPrice.instrument_id.in_(instruments)
        )
    ).one()
    actions = db.exec(
        select(
            func.count(CorporateAction.id),
            func.max(CorporateAction.updated_at),
            func.max(CorporateAction.id),
            func.count(CorporateAction.id).filter(CorporateAction.status == "active"),
        ).where(CorporateAction.instrument_id.in_(instruments))
    ).one()
    credits = db.exec(
        select(
            func.count(CorporateActionCredit.id),
            func.max(CorporateActionCredit.id),
            func.sum(CorporateActionCredit.version),
            func.count(CorporateActionCredit.id).filter(
                CorporateActionCredit.reconciliation_status == "automatic_pending"
            ),
        ).where(CorporateActionCredit.portfolio_id.in_(portfolios))
    ).one()
    quotes = db.exec(
        select(func.max(CurrentQuote.updated_at), func.max(CurrentQuote.quoted_at)).where(
            CurrentQuote.instrument_id.in_(instruments)
        )
    ).one()
    traded = db.exec(
        select(func.count(Instrument.id), func.max(Instrument.classification_updated_at)).where(
            Instrument.id.in_(instruments)
        )
    ).one()
    # The investor's table for a fund decides its come-cotas.
    regimes = db.exec(
        select(func.count(FundTaxRegime.id), func.max(FundTaxRegime.id), func.max(FundTaxRegime.updated_at)).where(
            FundTaxRegime.user_id == user_id
        )
    ).one()
    # CDI and IPCA value the bank-issued titles on the curve.
    indexes = db.exec(
        select(func.count(BenchmarkQuote.id), func.max(BenchmarkQuote.updated_at)).where(
            BenchmarkQuote.benchmark.in_(("cdi", "ipca"))
        )
    ).one()
    return (
        today,
        tuple(trades),
        tuple(prices),
        tuple(actions),
        tuple(credits),
        tuple(quotes),
        tuple(traded),
        tuple(regimes),
        tuple(indexes),
    )


# The last whole result per (user, portfolio): a few hundred KB each.
_cache: dict[tuple[int, int | None], tuple[tuple, PortfolioEvolutionResponse]] = {}
_cache_lock = threading.Lock()
CACHE_ENTRIES = 16


def evolution_for(
    db: Session, user_id: int, portfolio_id: int | None = None, period: str = "all", today: date | None = None
) -> PortfolioEvolutionResponse:
    """The evolution of one portfolio (or all) over a period, from the cache
    while nothing changed."""
    today = today or date.today()
    key = (user_id, portfolio_id)
    version = evolution_version(db, user_id, portfolio_id, today)
    with _cache_lock:
        cached = _cache.get(key)
    if cached is None or cached[0] != version:
        whole = portfolio_evolution(db, user_id, portfolio_id, today=today)
        with _cache_lock:
            if len(_cache) >= CACHE_ENTRIES and key not in _cache:
                _cache.pop(next(iter(_cache)))
            _cache[key] = (version, whole)
    else:
        whole = cached[1]
    return period_slice(whole, period)


def forget_evolution() -> None:
    """Drop every cached result (tests, and a database swapped underneath)."""
    with _cache_lock:
        _cache.clear()


def _add_banks(
    db: Session,
    banks: dict[int, list[Movement]],
    instruments: dict[int, Instrument],
    days: list[date],
    today: date,
    invested,
    value,
    purchases,
    sales,
    redemption_taxes,
) -> None:
    """Bank-issued fixed income on the curve (CDI and IPCA stored). A
    redemption or the maturity is a sale; the IR and IOF withheld come off
    the result that day, as Tesouro Direto's."""
    if not banks:
        return
    from ..bank_securities.services import bank_ledger, curve

    first = min(m.movement_date for items in banks.values() for m in items)
    rates = curve(db, first, today)
    for instrument_id, items in banks.items():
        state = bank_ledger(db, instruments[instrument_id], items, today, days=days, rates=rates)
        for day, flow in state.flows.items():
            at = bisect_left(days, day)
            if at >= len(days):
                continue
            target = days[at]
            purchases[target] += flow.purchases
            sales[target] += flow.sales
            redemption_taxes[target] += flow.kept
        for day in days:
            snapshot = state.snapshots.get(day)
            if snapshot is None:
                continue
            invested[day] += snapshot.cost
            value[day] += snapshot.value


def _add_debts(
    db: Session,
    debts: dict[int, list[Movement]],
    instruments: dict[int, Instrument],
    days: list[date],
    today: date,
    invested,
    value,
    purchases,
    sales,
    distributions,
    redemption_taxes,
) -> None:
    """Debentures (ANBIMA's indicative price, else the SND's curve), CRI and
    CRA (their own curve). Interest and premiums are distributions on the
    payment day; maturity and early redemption are sales; IR and IOF withheld
    come off the result that day, as Tesouro Direto's."""
    if not debts:
        return
    from ..corporate_debt.services import corporate_ledger

    for instrument_id, items in debts.items():
        state = corporate_ledger(db, instruments[instrument_id], items, today, days=days)
        for day, flow in state.flows.items():
            at = bisect_left(days, day)
            if at >= len(days):
                continue
            target = days[at]
            purchases[target] += flow.purchases
            sales[target] += flow.sales
            distributions[target] += flow.distributions
            redemption_taxes[target] += flow.kept
        for day in days:
            snapshot = state.snapshots.get(day)
            if snapshot is None:
                continue
            invested[day] += snapshot.cost
            value[day] += snapshot.value
