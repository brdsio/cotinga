"""Persisted market data + investor ledger -> reproducible presentation series."""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal, localcontext

from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, select

from ..core.decimals import financial_precision
from ..market.official_distributions import OFFICIAL_SOURCES, origin
from ..models import (
    CorporateAction,
    CorporateActionCredit,
    CurrentQuote,
    DailyPrice,
    Instrument,
    Movement,
    Portfolio,
    utc_now,
)
from .ledger import (
    ONE,
    QUANTITY_EVENTS,
    ZERO,
    aggregate,
    distribution_units_date,
    eligibility,
    normalized_price,
    quantity_factor,
    replay,
    replay_dates,
    source_amount_per_share,
    units_today,
)


def instrument_actions(db: Session, instrument_id: int, *, include_superseded: bool = False):
    """The instrument's events; superseded ones (replaced by an official
    document) only when asked, for comparison and manual corrections."""
    query = select(CorporateAction).where(CorporateAction.instrument_id == instrument_id)
    if not include_superseded:
        query = query.where(CorporateAction.status == "active")
    return list(db.exec(query.order_by(CorporateAction.id)).all())


def investor_trades(db: Session, user_id: int, instrument_id: int):
    return list(
        db.exec(
            select(Movement).where(
                Movement.user_id == user_id, Movement.instrument_id == instrument_id, Movement.deleted_at.is_(None)
            )
        ).all()
    )


def action_fingerprint(action: CorporateAction):
    fields = (
        "instrument_id",
        "event_type",
        "distribution_type",
        "eligibility_date",
        "ex_date",
        "amount_per_share",
        "currency",
        "payment_date",
        "withholding_per_share",
    )
    values = {}
    for field in fields:
        value = getattr(action, field)
        text = format(value, "f") if isinstance(value, Decimal) else str(value)
        values[field] = text.rstrip("0").rstrip(".") if isinstance(value, Decimal) and "." in text else text
    snapshot = json.dumps(values, sort_keys=True)
    return hashlib.sha256(snapshot.encode()).hexdigest()


def validate_ledger(db: Session, user_id: int, instrument_id: int):
    trades = investor_trades(db, user_id, instrument_id)
    shorts: set[int] = set()
    replay_dates(trades, instrument_actions(db, instrument_id), [date.today()], short_trade_ids=shorts)
    # A confirmed short sale stops being one once an earlier purchase covers
    # it (a note imported out of order). Without the flag, removing that
    # purchase asks for confirmation again instead of reopening a short.
    for trade in trades:
        if trade.short_sale and trade.id not in shorts:
            trade.short_sale = False
            db.add(trade)


def review_changed_receipts(db: Session, user_id: int, instrument_id: int):
    actions = instrument_actions(db, instrument_id)
    trades = investor_trades(db, user_id, instrument_id)
    portfolios = set(db.exec(select(Portfolio.id).where(Portfolio.user_id == user_id)).all())
    for action in actions:
        if action.event_type != "cash_distribution":
            continue
        groups = eligibility(trades, actions, action)
        for credit in db.exec(
            select(CorporateActionCredit).where(
                CorporateActionCredit.corporate_action_id == action.id,
                CorporateActionCredit.portfolio_id.in_(portfolios),
            )
        ).all():
            if credit.reconciliation_status in {"automatic", "automatic_pending"}:
                continue
            holding = groups.get((credit.portfolio_id, credit.investment_account_id)) if groups is not None else None
            expected = holding.quantity if holding else ZERO
            changed = credit.event_fingerprint and credit.event_fingerprint != action_fingerprint(action)
            if credit.eligible_quantity is None or expected != credit.eligible_quantity or changed:
                credit.reconciliation_status = "needs_review"
                db.add(credit)


def recognition_values(action, quantity, today, amount_per_share=None):
    """Book source amounts deterministically using the configured ex-date convention.

    ``amount_per_share`` is the amount in the units held on the ex-date (see
    ``source_amount_per_share``); it defaults to the stored source value.
    """
    amount = action.amount_per_share if amount_per_share is None else amount_per_share
    cutoff = action.eligibility_date or action.ex_date
    if quantity is None or quantity <= ZERO:
        return None, "Quantidade elegível indisponível."
    if not cutoff:
        return None, "Data de elegibilidade não informada pela fonte."
    # Product convention: declared Yahoo distributions are booked on ex-date
    # when no payment date is provided. This is not evidence of bank settlement.
    booking_date = action.payment_date or action.ex_date
    if not booking_date:
        return None, "Evento sem data para contabilização."
    if booking_date < cutoff:
        return None, "Data de contabilização anterior à elegibilidade."
    if booking_date > today:
        return None, "Contabilização futura."
    if amount is None or amount < ZERO:
        return None, "Valor por unidade indisponível."
    gross = quantity * amount
    tax = action.withholding_per_share
    if tax is None:
        # An official JCP whose rate is unknown (it spans a rate change).
        if action.distribution_type == "jcp" and action.source in OFFICIAL_SOURCES:
            return None, "Retenção do JCP não estimada. Confira o valor no extrato."
        return (gross, None, gross), None
    if not ZERO <= tax <= amount:
        return None, "Retenção informada incompatível com o valor bruto."
    withholding = quantity * tax
    return (gross, withholding, gross - withholding), None


def corrected_scopes(
    db: Session, instrument_id: int, portfolios: set[int], basis: list[CorporateAction] | None = None
) -> set[tuple[date, int, int]]:
    """(ex-date, portfolio, account) of manual corrections of superseded
    events: the correction stands for its day, over the official events.
    ``basis``: the instrument's events with the superseded ones, if loaded."""
    if basis is None:
        basis = instrument_actions(db, instrument_id, include_superseded=True)
    superseded = {old.id: old.ex_date for old in basis if old.status != "active" and old.ex_date}
    if not superseded:
        return set()
    # One query for every superseded event, not one per event.
    return {
        (superseded[credit.corporate_action_id], credit.portfolio_id, credit.investment_account_id)
        for credit in db.exec(
            select(CorporateActionCredit).where(
                CorporateActionCredit.corporate_action_id.in_(set(superseded)),
                CorporateActionCredit.portfolio_id.in_(portfolios),
            )
        ).all()
        if credit.reconciliation_status not in {"automatic", "automatic_pending"}
    }


@financial_precision()
def recognize_distributions(
    db: Session,
    user_id: int,
    instrument_id: int,
    *,
    basis: list[CorporateAction] | None = None,
    portfolios: set[int] | None = None,
) -> bool:
    """Idempotent per investor/event/custody; manual corrections are never rewritten.

    ``basis`` (every event of the instrument, superseded ones included, by id)
    and ``portfolios`` (the user's) save their queries when the caller
    already has them. Returns whether any credit was written.
    """
    if basis is None:
        basis = instrument_actions(db, instrument_id, include_superseded=True)  # Yahoo's units
    actions = [action for action in basis if action.status == "active"]
    trades = investor_trades(db, user_id, instrument_id)
    instrument = db.get(Instrument, instrument_id)
    if portfolios is None:
        portfolios = set(db.exec(select(Portfolio.id).where(Portfolio.user_id == user_id)).all())
    corrected = corrected_scopes(db, instrument_id, portfolios, basis)
    written = False
    distributions = [action for action in actions if action.event_type == "cash_distribution"]
    moves = [action for action in actions if action.event_type in QUANTITY_EVENTS]  # What eligibility replays.
    # Every credit of these events in one query, not one per event.
    credits: dict[int, dict[tuple[int, int], CorporateActionCredit]] = {action.id: {} for action in distributions}
    if distributions:
        for credit in db.exec(
            select(CorporateActionCredit).where(
                CorporateActionCredit.corporate_action_id.in_(set(credits)),
                CorporateActionCredit.portfolio_id.in_(portfolios),
            )
        ).all():
            credits[credit.corporate_action_id][(credit.portfolio_id, credit.investment_account_id)] = credit
    for action in distributions:
        groups = eligibility(trades, moves, action) or {}
        groups = {scope: holding for scope, holding in groups.items() if (action.ex_date, *scope) not in corrected}
        existing = credits[action.id]
        for scope in set(groups) | set(existing):
            credit = existing.get(scope)
            if credit and credit.reconciliation_status not in {"automatic", "automatic_pending"}:
                continue
            holding = groups.get(scope)
            values, _ = recognition_values(
                action, holding.quantity if holding else None, date.today(), source_amount_per_share(action, basis)
            )
            if values is None or action.currency != instrument.currency:
                if credit and credit.reconciliation_status != "automatic_pending":
                    db.exec(
                        update(CorporateActionCredit)
                        .where(
                            CorporateActionCredit.id == credit.id,
                            CorporateActionCredit.version == credit.version,
                            CorporateActionCredit.reconciliation_status.in_(["automatic", "automatic_pending"]),
                        )
                        .values(reconciliation_status="automatic_pending", amount=ZERO, version=credit.version + 1)
                        .execution_options(synchronize_session=False)
                    )
                    db.expire(credit)
                    written = True
                continue
            gross, tax, net = values
            expected = dict(
                credited_date=action.payment_date or action.ex_date,
                amount=net,
                gross_amount=gross,
                withholding=tax,
                eligible_quantity=holding.quantity,
                currency=action.currency,
                event_fingerprint=action_fingerprint(action),
                receipt_account_id=scope[1],
                reconciliation_status="automatic",
            )
            if credit is None:
                db.exec(
                    insert(CorporateActionCredit)
                    .values(
                        corporate_action_id=action.id,
                        portfolio_id=scope[0],
                        investment_account_id=scope[1],
                        created_at=utc_now(),
                        **expected,
                    )
                    .on_conflict_do_nothing(
                        index_elements=["corporate_action_id", "portfolio_id", "investment_account_id"]
                    )
                )
                written = True
            elif any(getattr(credit, key) != value for key, value in expected.items()):
                db.exec(
                    update(CorporateActionCredit)
                    .where(
                        CorporateActionCredit.id == credit.id,
                        CorporateActionCredit.version == credit.version,
                        CorporateActionCredit.reconciliation_status.in_(["automatic", "automatic_pending"]),
                    )
                    .values(**expected, version=credit.version + 1)
                    .execution_options(synchronize_session=False)
                )
                db.expire(credit)
                written = True
    db.flush()
    return written


def _strings(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _strings(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_strings(item) for item in value]
    return value


def investment_history(
    db: Session,
    instrument: Instrument,
    trades: list[Movement],
    position,
    user_id: int,
    portfolio_id: int | None = None,
    account_id: int | None = None,
):
    with localcontext() as ctx:
        ctx.prec = 50
        recognize_distributions(db, user_id, instrument.id)
        db.commit()
        return _strings(_history(db, instrument, trades, position, user_id, portfolio_id, account_id))


def _history(db, instrument, trades, position, user_id, portfolio_id, account_id):
    today = date.today()
    actions = instrument_actions(db, instrument.id)
    every_action = instrument_actions(db, instrument.id, include_superseded=True)
    prices = list(
        db.exec(
            select(DailyPrice)
            .where(DailyPrice.instrument_id == instrument.id, DailyPrice.trading_date <= today)
            .order_by(DailyPrice.trading_date)
        ).all()
    )
    from ..market.data import sync_record

    sync = sync_record(db, instrument.id)
    portfolios = set(db.exec(select(Portfolio.id).where(Portfolio.user_id == user_id)).all())
    if portfolio_id is not None:
        portfolios &= {portfolio_id}
    credits_query = (
        select(CorporateActionCredit)
        .join(CorporateAction, CorporateAction.id == CorporateActionCredit.corporate_action_id)
        .where(CorporateAction.instrument_id == instrument.id, CorporateActionCredit.portfolio_id.in_(portfolios))
    )
    if account_id is not None:
        credits_query = credits_query.where(CorporateActionCredit.investment_account_id == account_id)
    credits = list(db.exec(credits_query).all())
    credits_by_scope = {(c.corporate_action_id, c.portfolio_id, c.investment_account_id): c for c in credits}
    # The history starts at the first movement: a short sale opens a position
    # without any purchase before it.
    first_purchase = min((t.movement_date for t in trades), default=None)
    first = first_purchase
    if first is None and credits:
        first = min(c.credited_date for c in credits)
    state = aggregate(replay(trades, actions, today))
    received_credits = [
        c for c in credits if c.credited_date <= today and c.reconciliation_status != "automatic_pending"
    ]
    received = sum((c.amount for c in received_credits), ZERO)
    cash_by_date: dict[date, Decimal] = {}
    for credit in received_credits:
        cash_by_date[credit.credited_date] = cash_by_date.get(credit.credited_date, ZERO) + credit.amount
    events, limitations = [], []

    def adjustment_ids(units_date):
        # Quantity events between the units of a record and today's units.
        return [
            a.id
            for a in actions
            if a.event_type in QUANTITY_EVENTS and a.effective_date and units_date < a.effective_date <= today
        ]

    def distribution_yield(amount, units_date):
        # Amount per share over the close of the data-com, both in the units of
        # that day. A stale close (no session in the prior week) gives no yield.
        if amount is None or units_date is None:
            return None
        price = next((p for p in reversed(prices) if p.trading_date <= units_date), None)
        if price is None or (units_date - price.trading_date).days > 7:
            return None
        _, historical, _ = normalized_price(price, actions, today)
        return amount / historical if historical else None

    origins: dict[int, dict] = {}

    def origin_of(action):
        if action.id not in origins:
            origins[action.id] = origin(db, action, lambda item: source_amount_per_share(item, every_action))
        return origins[action.id]

    corrected = corrected_scopes(db, instrument.id, portfolios)
    credited_actions = {c.corporate_action_id for c in credits}
    # A superseded event stays visible only through a manual correction.
    shown = [a for a in every_action if a.status == "active" or a.id in credited_actions]
    for action in shown:
        day = action.ex_date or action.effective_date or action.reported_date
        superseded = action.status != "active"
        if action.event_type != "cash_distribution":
            if day and first and first <= day <= today:
                # Units held the day before: an event after the position closed
                # did not touch the investor's account (chart only).
                held = aggregate(replay(trades, actions, day - timedelta(days=1))).quantity
                # Units just before and after the event, as the ledger applies
                # it: on its effective day, ahead of that day's trades, with
                # fractions dropped per account.
                before = after = None
                if action.effective_date:
                    prior = [t for t in trades if t.movement_date < action.effective_date]
                    before = aggregate(replay(prior, actions, action.effective_date - timedelta(days=1))).quantity
                    after = aggregate(replay(prior, actions, action.effective_date)).quantity
                events.append(
                    {
                        "id": f"action:{action.id}",
                        "action_id": action.id,
                        "type": action.event_type,
                        "date": day,
                        "source": action.source,
                        "ratio_numerator": action.ratio_numerator,
                        "ratio_denominator": action.ratio_denominator,
                        "quantity_before": before,
                        "quantity_after": after,
                        "market_only": held == 0,
                    }
                )
            continue
        groups = eligibility(trades, actions, action)
        if groups is not None and not superseded:
            groups = {scope: holding for scope, holding in groups.items() if (action.ex_date, *scope) not in corrected}
        emitted = len(events)
        relevant_credits = [c for c in credits if c.corporate_action_id == action.id]
        scopes = set(groups or {}) | {(c.portfolio_id, c.investment_account_id) for c in relevant_credits}
        if superseded:
            scopes = {(c.portfolio_id, c.investment_account_id) for c in relevant_credits}
        if groups is None:
            scopes |= {(t.portfolio_id, t.investment_account_id) for t in trades}
            limitations.append(
                "Há eventos sem data de elegibilidade suficiente; "
                "a quantidade e os valores devidos não foram estimados."
            )
        for target_portfolio, target_account in sorted(scopes):
            holding = (groups or {}).get((target_portfolio, target_account))
            quantity = holding.quantity if holding else None
            stored_credit = credits_by_scope.get((action.id, target_portfolio, target_account))
            credit = (
                stored_credit if stored_credit and stored_credit.reconciliation_status != "automatic_pending" else None
            )
            if groups is not None and (quantity is None or quantity <= 0) and not credit:
                continue
            amount = source_amount_per_share(action, every_action)
            units_date = distribution_units_date(action)
            # Display in today's units; the event keeps the units of its day.
            factor = quantity_factor(actions, units_date, today) if units_date else ONE
            gross = quantity * amount if quantity is not None and amount is not None else None
            status = (
                (
                    "needs_review"
                    if credit.reconciliation_status == "needs_review"
                    or credit.eligible_quantity is not None
                    and quantity != credit.eligible_quantity
                    else "received"
                )
                if credit
                else "receivable"
                if (action.payment_date or action.ex_date) and (action.payment_date or action.ex_date) > today
                else "unconfirmed"
            )
            tax = (
                quantity * action.withholding_per_share
                if quantity is not None
                and action.withholding_per_share is not None
                and action.withholding_per_share >= ZERO
                else None
            )
            if tax is None and quantity is not None and action.distribution_type == "dividend":
                tax = ZERO  # Dividends have no withholding: gross is what is received.
            calculated_net = gross - tax if gross is not None and tax is not None and tax <= gross else None
            _, pending_reason = recognition_values(action, quantity, today, amount)
            if action.currency != instrument.currency:
                pending_reason = "Moeda do evento incompatível com o instrumento."
            if pending_reason and not credit:
                limitations.append(f"Provento {action.id}: {pending_reason}")
            events.append(
                {
                    "id": f"distribution:{action.id}:{target_portfolio}:{target_account}",
                    "action_id": action.id,
                    "type": action.distribution_type or "cash_distribution",
                    "date": day,
                    "eligibility_date": action.eligibility_date,
                    "eligibility_basis": "explicit"
                    if action.eligibility_date
                    else "before_ex_date"
                    if action.ex_date
                    else "unknown",
                    "ex_date": action.ex_date,
                    "payment_date": action.payment_date,
                    "received_date": credit.credited_date if credit else None,
                    "manual_override": credit is not None
                    and credit.reconciliation_status not in {"automatic", "automatic_pending"},
                    "recognition": "manual"
                    if credit and credit.reconciliation_status not in {"automatic", "automatic_pending"}
                    else "automatic"
                    if credit
                    else "pending",
                    "pending_reason": pending_reason if not credit else None,
                    "recognition_basis": "manual"
                    if credit and credit.reconciliation_status not in {"automatic", "automatic_pending"}
                    else "payment_date"
                    if action.payment_date
                    else "ex_date_convention",
                    "tax_treatment": (
                        "estimated"
                        if tax is not None
                        and not (credit and credit.reconciliation_status not in {"automatic", "automatic_pending"})
                        and json.loads(action.raw_data or "{}").get("withholding_basis") == "jcp_rate"
                        else "known"
                        if (credit and credit.withholding is not None) or tax is not None
                        else "source_amount_without_tax_estimate"
                    ),
                    "portfolio_id": target_portfolio,
                    "investment_account_id": target_account,
                    "eligible_quantity": quantity,
                    "amount_per_share": amount,
                    "unit_factor": factor,
                    "adjustment_action_ids": adjustment_ids(units_date) if units_date else [],
                    "adjusted_quantity": units_today(quantity, actions, units_date, today)
                    if quantity is not None and units_date
                    else quantity,
                    "adjusted_amount_per_share": amount / factor if amount is not None else None,
                    "yield": distribution_yield(amount, units_date),
                    "gross_amount": credit.gross_amount if credit and credit.gross_amount is not None else gross,
                    "withholding": credit.withholding if credit else tax,
                    "net_amount": credit.amount if credit else calculated_net,
                    "status": status,
                    "source": action.source,
                    "currency": action.currency,
                    "calculated_gross_amount": gross,
                    "note": credit.note if credit else None,
                    "actual_gross_amount": credit.gross_amount if credit else None,
                    "calculated_withholding": tax,
                    "receipt_account_id": credit.receipt_account_id if credit else None,
                    "superseded": superseded,
                    "origin": origin_of(action),
                    "tax_warning": (
                        "Aprovado em 2025 e pago em 2026: IR estimado em 15%. "
                        "Confira no informe da corretora se a retenção foi de 15% ou 17,5%."
                        if json.loads(action.raw_data or "{}").get("rate_transition")
                        and not (credit and credit.reconciliation_status not in {"automatic", "automatic_pending"})
                        else None
                    ),
                }
            )
            events[-1]["receipt_version"] = stored_credit.version if stored_credit else 0
            events[-1]["history_date"] = credit.credited_date if credit else action.payment_date or day
        if (
            len(events) == emitted
            and not superseded
            and trades
            and groups is not None
            and day
            and first
            and first <= day <= today
            and not any(item[0] == action.ex_date for item in corrected)
        ):
            # Paid while the investor held nothing (e.g. after closing): market
            # context for the chart, not part of the investor's history.
            amount = source_amount_per_share(action, every_action)
            units_date = distribution_units_date(action)
            factor = quantity_factor(actions, units_date, today) if units_date else ONE
            events.append(
                {
                    "id": f"market:{action.id}",
                    "action_id": action.id,
                    "market_only": True,
                    "type": action.distribution_type or "cash_distribution",
                    "date": day,
                    "ex_date": action.ex_date,
                    "payment_date": action.payment_date,
                    "amount_per_share": amount,
                    "unit_factor": factor,
                    "adjusted_amount_per_share": amount / factor if amount is not None else None,
                    "yield": distribution_yield(amount, units_date),
                    "source": action.source,
                    "currency": action.currency,
                    "origin": origin_of(action),
                }
            )
    events += distribution_gaps(db, instrument, trades, every_action, first, today)
    accounted = received
    cumulative, cash_series = ZERO, []
    for cash_day, amount in sorted(cash_by_date.items()):
        cumulative += amount
        cash_series.append({"date": cash_day, "amount": amount, "cumulative_distributions": cumulative})
    # Build points on observed sessions and ledger/event dates. No weekend prices.
    price_by_day = {p.trading_date: p for p in prices if first and p.trading_date >= first}
    missing_dates = {date.fromisoformat(value) for value in json.loads(sync.missing_dates)} if sync else set()
    days = set(price_by_day) | {t.movement_date for t in trades}
    days |= {a.effective_date for a in actions if a.effective_date and first and first <= a.effective_date <= today}
    days |= {d for d in missing_dates if first and first <= d <= today}
    days |= set(cash_by_date)
    quote = db.exec(select(CurrentQuote).where(CurrentQuote.instrument_id == instrument.id)).one_or_none()
    if quote and prices and quote.quoted_at.date() < prices[-1].trading_date:
        quote = None  # A stale intraday quote must not replace a historical close.
    if quote and first and quote.quoted_at.date() >= first and quote.quoted_at.date() <= today:
        days.add(quote.quoted_at.date())
    points = []
    previous_day = None
    closed_trade_ids: set[int] = set()
    _, daily_holdings = replay_dates(trades, actions, list(days), closed_trade_ids=closed_trade_ids)
    # Only quantity events change units: thousands of points, a handful of events.
    moves = [a for a in actions if a.event_type in QUANTITY_EVENTS and a.effective_date]
    for day in sorted(days):
        if first is None or day < first:
            continue
        holding = daily_holdings[day]
        price = price_by_day.get(day)
        normalized, historical, factor = normalized_price(price, moves, today) if price else (None, None, None)
        intraday = bool(quote and quote.quoted_at.date() == day and (not price or quote.updated_at > price.updated_at))
        if intraday:
            factor = quantity_factor(moves, day, today)
            historical = quote.price
            normalized = quote.price / factor
        if price and normalized is None:
            limitations.append("Há preços sem base de ajuste verificável; esses pontos não foram valorizados.")
        # A visible break for long missing stretches, without inventing prices.
        if previous_day and (day - previous_day).days > 7:
            points.append(
                {
                    "date": previous_day + timedelta(days=1),
                    "price": None,
                    "historical_close": None,
                    "source_close": None,
                    "quantity": None,
                    "cost": None,
                    "market_value": None,
                    "unit_factor": None,
                    "intraday": False,
                    "gap": True,
                }
            )
        points.append(
            {
                "date": day,
                "price": normalized,
                "historical_close": historical,
                "source_close": quote.price if intraday else price.close if price else None,
                "source": quote.source if intraday else price.source if price else None,
                "source_updated_at": (quote.updated_at if intraday else price.updated_at if price else None),
                "adjustment_basis": "unadjusted_intraday" if intraday else price.adjustment_basis if price else None,
                "basis_date": quote.quoted_at.date() if intraday else price.basis_date if price else None,
                "quantity": holding.quantity,
                "cost": holding.cost,
                "market_value": holding.quantity * historical
                if historical is not None
                else ZERO
                if holding.quantity == 0
                else None,
                "unit_factor": factor,
                "adjustment_event_ids": [a.id for a in moves if day < a.effective_date <= today],
                "intraday": intraday,
                "gap": historical is None,
            }
        )
        previous_day = day
    price_days = [p.trading_date for p in prices]
    for trade in trades:
        # Keep operation's real price, but anchor marker to an actual session.
        observation = next((day for day in price_days if day >= trade.movement_date), None)
        # Display in today's units; the operation keeps the units of its day.
        factor = quantity_factor(actions, trade.movement_date, today)
        events.append(
            {
                "id": f"trade:{trade.id}",
                "trade_id": trade.id,
                "type": trade.movement_type,
                "date": trade.movement_date,
                "observation_date": observation
                if observation and (observation - trade.movement_date).days <= 7
                else None,
                "quantity": trade.quantity,
                "unit_price": trade.unit_price,
                "fees": trade.fees,
                "unit_factor": factor,
                "adjustment_action_ids": adjustment_ids(trade.movement_date),
                "adjusted_quantity": units_today(trade.quantity, actions, trade.movement_date, today),
                "adjusted_unit_price": trade.unit_price / factor,
                "position_closed": trade.id in closed_trade_ids,
                "day_trade": trade.day_trade,
                "amount": trade.quantity * trade.unit_price
                + (trade.fees if trade.movement_type == "buy" else -trade.fees),
                "investment_account_id": trade.investment_account_id,
                "portfolio_id": trade.portfolio_id,
            }
        )
    current_value = (
        position.current_market_value
        if position and position.current_market_value is not None
        else position.market_value
        if position
        else ZERO
        if state.quantity == 0
        else None
    )
    unrealized = current_value - state.cost if current_value is not None else None
    unconfirmed = current_value is None or any(
        e.get("status") in {"unconfirmed", "needs_review"}
        or e.get("status") == "received"
        and e.get("tax_treatment") == "source_amount_without_tax_estimate"
        and not e.get("manual_override")
        for e in events
    )
    # This is a documented recorded-cash result, not a claim of complete returns.
    economic = state.realized + unrealized + accounted if unrealized is not None else None
    if any(
        e.get("recognition_basis") == "ex_date_convention"
        or e.get("tax_treatment") == "source_amount_without_tax_estimate"
        for e in events
    ):
        limitations.append(
            "Proventos do Yahoo sem data de pagamento são contabilizados na data-ex por convenção do Cotinga. "
            "O valor informado pela fonte não comprova liquidação na conta. "
            "Retenções desconhecidas não são estimadas e podem alterar o ganho."
        )
    if any(e.get("status") == "needs_review" for e in events):
        limitations.append("Há recebimentos confirmados que precisam ser revistos após alterações no histórico.")
    if not prices:
        limitations.append("Não há fechamentos históricos disponíveis para este período.")
    return {
        "first_purchase_date": first_purchase,
        "through": today,
        "points": points,
        "events": sorted(
            events,
            key=lambda e: (
                str(e.get("history_date") or e.get("date") or ""),
                e.get("trade_id") or e.get("action_id") or 0,
                e["id"],
            ),
            reverse=True,
        ),
        "cash_series": cash_series,
        "summary": {
            "quantity": state.quantity,
            "cost": state.cost,
            "average_price": state.cost / state.quantity if state.quantity else None,
            "market_value": current_value,
            "unrealized": unrealized,
            "unrealized_percentage": unrealized / state.cost if unrealized is not None and state.cost else None,
            "realized": state.realized,
            "net_purchases": state.purchases,
            "net_sales": state.sales,
            "distributions_received": received,
            "distributions_accounted": accounted,
            "distributions_unconfirmed": sum(
                (
                    e["net_amount"] if e["net_amount"] is not None else e["gross_amount"]
                    for e in events
                    if e.get("status") == "unconfirmed" and e.get("gross_amount") is not None
                ),
                ZERO,
            ),
            "distributions_receivable": sum(
                (
                    e["net_amount"] if e["net_amount"] is not None else e["gross_amount"]
                    for e in events
                    if e.get("status") == "receivable" and e.get("gross_amount") is not None
                ),
                ZERO,
            ),
            "economic_result": economic,
            "economic_result_partial": unconfirmed,
            "has_sales": any(t.movement_type == "sell" for t in trades),
        },
        "limitations": list(dict.fromkeys(limitations)),
        "updated_at": sync.last_success_at if sync else None,
        "sync_status": sync.status if sync else "pending",
    }


def distribution_gaps(
    db: Session, instrument: Instrument, trades, actions, first: date | None, today: date
) -> list[dict]:
    """Ex-dates in B3's official quotes (the DISMES counter changed) with no
    known event, while the investor held the security: a distribution, a
    quantity event or subscription rights may be missing from every source."""
    from ..market.quantity_events import ex_sessions, marker_label, marker_text

    if first is None or instrument.market != "B3":
        return []
    known = {a.ex_date for a in actions if a.ex_date} | {a.effective_date for a in actions if a.effective_date}
    gaps = []
    sessions = ex_sessions(db, instrument.id, first, today)
    for day in sorted(sessions):
        if any(abs((day - other).days) <= 3 for other in known):
            continue
        held = aggregate(replay(trades, [a for a in actions if a.status == "active"], day - timedelta(days=1))).quantity
        if held <= 0:
            continue
        # What B3's code says went ex ("EB": ex-bonificação); None when unknown.
        marker = sessions[day]["marker"]
        gaps.append(
            {
                "id": f"gap:{day.isoformat()}",
                "type": "distribution_gap",
                "date": day,
                "history_date": day,
                "ex_date": day,
                "source": "b3_cotahist",
                "marker": marker,
                "label": marker_label(marker),
                "marker_text": marker_text(marker),
                "quantity_gap": bool(marker) and any(letter in marker[1:] for letter in "BG"),
            }
        )
    return gaps


def review_credits(db: Session, user_id: int, instrument_id: int) -> None:
    """Book one investor's credits of the instrument after its events or
    trades changed: receipts already confirmed are reviewed, then the
    distributions are recognized (``market.data.reconcile_credits`` calls it)."""
    review_changed_receipts(db, user_id, instrument_id)
    recognize_distributions(db, user_id, instrument_id)
