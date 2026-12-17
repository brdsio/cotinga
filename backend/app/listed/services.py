"""Listed securities (B3): trades, the investment's page, the stored quote and
the confirmation of a distribution."""

from __future__ import annotations

import json
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..core.decimals import financial_precision
from ..core.errors import ResourceNotFoundError
from ..core.time_weighted import InstrumentReturns
from ..market.instrument_classification import classify_from_catalog, confirm_type
from ..models import (
    BANK_MARKET,
    BOND_MARKET,
    DEBENTURE_MARKET,
    FUND_MARKET,
    LISTED_MOVEMENTS,
    SECURITIZED_MARKET,
    CorporateAction,
    CorporateActionCredit,
    Instrument,
    InvestmentAccount,
    Movement,
    MovementRevision,
    Portfolio,
    utc_now,
)
from ..schemas import (
    CreateTradeRequest,
    InstrumentQuoteResponse,
    ListedDetailsResponse,
    PositionComponentResponse,
    TradeResponse,
    UpdateTradeRequest,
)
from .analytics import (
    instrument_actions,
    investment_history,
    recognize_distributions,
)
from .analytics import (
    review_changed_receipts as _review_changed_receipts,
)
from .analytics import (
    validate_ledger as _validate_ledger,
)
from .ledger import (
    aggregate,
    eligibility,
    replay,
    source_amount_per_share,
)
from .positions import latest_instrument_prices, listed_positions, valuation_prices


class TradeConflictError(Exception):
    pass


@financial_precision()
def trade_response(trade: Movement, instrument: Instrument) -> TradeResponse:
    gross = trade.quantity * trade.unit_price
    return TradeResponse(
        id=trade.id,
        instrument_id=trade.instrument_id,
        portfolio_id=trade.portfolio_id,
        investment_account_id=trade.investment_account_id,
        ticker=instrument.ticker,
        market=instrument.market,
        trade_date=trade.movement_date,
        quantity=trade.quantity,
        unit_price=trade.unit_price,
        fees=trade.fees,
        gross_value=gross,
        total_disbursement=gross + trade.fees if trade.movement_type == "buy" else gross - trade.fees,
        operation_type=trade.movement_type,
        created_at=trade.created_at,
        version=trade.version,
        short_sale=trade.short_sale,
        market_check=trade.market_check,
        market_check_note=trade.market_check_note,
    )


def create_trade(db: Session, user_id: int, payload: CreateTradeRequest) -> tuple[TradeResponse, bool]:
    submission_id = str(payload.submission_id)
    existing = db.exec(
        select(Movement).where(Movement.user_id == user_id, Movement.submission_id == submission_id)
    ).one_or_none()
    if existing:
        if existing.deleted_at is not None:
            raise TradeConflictError(
                "Esta operação já foi excluída. Abra um novo registro para cadastrar outra compra."
            )
        instrument = db.get(Instrument, existing.instrument_id)
        assert instrument is not None
        return trade_response(existing, instrument), False
    portfolio = db.exec(
        select(Portfolio).where(Portfolio.id == payload.portfolio_id, Portfolio.user_id == user_id)
    ).one_or_none()
    account = db.exec(
        select(InvestmentAccount).where(
            InvestmentAccount.id == payload.investment_account_id, InvestmentAccount.user_id == user_id
        )
    ).one_or_none()
    if portfolio is None:
        raise ResourceNotFoundError("Portfólio não encontrado.")
    if account is None:
        raise ResourceNotFoundError("Banco ou corretora não encontrado.")
    if account.default_currency != "BRL":
        raise ValueError("Nesta etapa, a compra deve usar uma conta em reais.")
    try:
        db.exec(
            sqlite_insert(Instrument)
            .values(market="B3", ticker=payload.ticker, currency="BRL", created_at=utc_now())
            .on_conflict_do_nothing(index_elements=["market", "ticker"])
        )
        instrument = db.exec(
            select(Instrument).where(Instrument.market == "B3", Instrument.ticker == payload.ticker)
        ).one()
        assert instrument.id is not None
        if payload.instrument_type:
            confirm_type(instrument, payload.instrument_type, user_id)
            db.add(instrument)
        trade = Movement(
            user_id=user_id,
            instrument_id=instrument.id,
            portfolio_id=portfolio.id,
            investment_account_id=account.id,
            submission_id=submission_id,
            movement_date=payload.trade_date,
            quantity=payload.quantity,
            unit_price=payload.unit_price,
            fees=payload.fees,
            movement_type=payload.operation_type,
            short_sale=payload.operation_type == "sell" and payload.short_sale,
        )
        db.add(trade)
        db.flush()
        _validate_ledger(db, user_id, instrument.id)
        db.commit()
        db.refresh(trade)
        return trade_response(trade, instrument), True
    except IntegrityError:
        db.rollback()
        existing = db.exec(
            select(Movement).where(Movement.user_id == user_id, Movement.submission_id == submission_id)
        ).one_or_none()
        if existing:
            if existing.deleted_at is not None:
                raise TradeConflictError(
                    "Esta operação já foi excluída. Abra um novo registro para cadastrar outra compra."
                ) from None
            instrument = db.get(Instrument, existing.instrument_id)
            assert instrument
            return trade_response(existing, instrument), False
        raise
    except Exception:
        db.rollback()
        raise


def investment_for_user(
    db: Session,
    user_id: int,
    instrument_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    *,
    returns: InstrumentReturns,
) -> ListedDetailsResponse:
    target = db.get(Instrument, instrument_id)
    if target is not None and target.market in (
        FUND_MARKET,
        BOND_MARKET,
        BANK_MARKET,
        DEBENTURE_MARKET,
        SECURITIZED_MARKET,
    ):
        raise ResourceNotFoundError("Investimento não encontrado neste contexto.")
    positions = listed_positions(db, user_id, portfolio_id, investment_account_id, instrument_id)
    db.commit()
    query = select(Movement).where(
        Movement.user_id == user_id,
        Movement.instrument_id == instrument_id,
        Movement.movement_type.in_(LISTED_MOVEMENTS),
    )
    if portfolio_id is not None:
        query = query.where(Movement.portfolio_id == portfolio_id)
    if investment_account_id is not None:
        query = query.where(Movement.investment_account_id == investment_account_id)
    history = list(db.exec(query.order_by(Movement.movement_date.desc(), Movement.id.desc())).all())
    if not history:
        receipts = (
            select(CorporateActionCredit.id)
            .join(CorporateAction, CorporateAction.id == CorporateActionCredit.corporate_action_id)
            .join(Portfolio, Portfolio.id == CorporateActionCredit.portfolio_id)
            .where(CorporateAction.instrument_id == instrument_id, Portfolio.user_id == user_id)
        )
        if portfolio_id is not None:
            receipts = receipts.where(CorporateActionCredit.portfolio_id == portfolio_id)
        if investment_account_id is not None:
            receipts = receipts.where(CorporateActionCredit.investment_account_id == investment_account_id)
        if db.exec(receipts.limit(1)).first() is None:
            raise ResourceNotFoundError("Investimento não encontrado neste contexto.")
    instrument = db.get(Instrument, instrument_id)
    assert instrument is not None
    # The catalog of B3's quotes may know the code better now (no network).
    classify_from_catalog(db, instrument)
    db.add(instrument)
    active = [trade for trade in history if trade.deleted_at is None]
    groups: dict[tuple[int, int], list[Movement]] = {}
    for trade in active:
        groups.setdefault((trade.portfolio_id, trade.investment_account_id), []).append(trade)
    components = []
    for (target_portfolio, account), trades in sorted(groups.items()):
        quantity, cost = _holding_totals(db, instrument_id, trades)
        if quantity:
            components.append(
                PositionComponentResponse(
                    portfolio_id=target_portfolio,
                    investment_account_id=account,
                    quantity=quantity,
                    acquisition_cost=cost,
                )
            )
    history_data = investment_history(
        db, instrument, active, positions[0] if positions else None, user_id, portfolio_id, investment_account_id
    )
    # Time-weighted, as the Resumo's quota of this investment alone: buying
    # more later does not dilute what was earned. Not for a short, whose
    # percentage stays over the sale.
    first = min(active, key=lambda item: (item.movement_date, item.id or 0), default=None)
    if first is not None and first.movement_type != "sell" and instrument.currency == "BRL":
        gross_return = returns(db, user_id, instrument_id, portfolio_id, investment_account_id, None)[0]
        history_data["summary"]["result_percentage"] = format(gross_return, "f") if gross_return is not None else None
    return ListedDetailsResponse(
        instrument_id=instrument_id,
        ticker=instrument.ticker,
        market=instrument.market,
        currency=instrument.currency,
        instrument_type=instrument.instrument_type,
        classification_source=instrument.classification_source,
        position=positions[0] if positions else None,
        trades=[trade_response(trade, instrument) for trade in active],
        components=components,
        deleted_count=len(history) - len(active),
        portfolio_id=portfolio_id,
        investment_account_id=investment_account_id,
        history=history_data,
    )


def correct_trade(
    db: Session, user_id: int, trade_id: int, version: int, payload: UpdateTradeRequest | None = None
) -> TradeResponse:
    trade = db.exec(
        select(Movement).where(
            Movement.id == trade_id,
            Movement.user_id == user_id,
            Movement.deleted_at.is_(None),
            Movement.movement_type.in_(LISTED_MOVEMENTS),
        )
    ).one_or_none()
    if trade is None:
        raise ResourceNotFoundError("Operação não encontrada ou já excluída.")
    if trade.version != version:
        raise TradeConflictError(
            "Esta operação foi alterada em outra sessão. Recarregue o histórico antes de tentar novamente."
        )
    before = trade.model_dump_json()
    try:
        original_instrument = db.get(Instrument, trade.instrument_id)
        assert original_instrument is not None
        changes_entitlement = payload is None or any(
            (
                payload.ticker != original_instrument.ticker,
                payload.portfolio_id != trade.portfolio_id,
                payload.investment_account_id != trade.investment_account_id,
                payload.trade_date != trade.movement_date,
                payload.quantity != trade.quantity,
            )
        )
        if payload is None:
            values = {"deleted_at": utc_now(), "version": version + 1}
        else:
            portfolio = db.exec(
                select(Portfolio).where(Portfolio.id == payload.portfolio_id, Portfolio.user_id == user_id)
            ).one_or_none()
            account = db.exec(
                select(InvestmentAccount).where(
                    InvestmentAccount.id == payload.investment_account_id, InvestmentAccount.user_id == user_id
                )
            ).one_or_none()
            if portfolio is None:
                raise ResourceNotFoundError("Portfólio não encontrado.")
            if account is None:
                raise ResourceNotFoundError("Plataforma não encontrada.")
            if account.default_currency != "BRL":
                raise ValueError("A operação deve usar uma conta em reais.")
            db.exec(
                sqlite_insert(Instrument)
                .values(market="B3", ticker=payload.ticker, currency="BRL", created_at=utc_now())
                .on_conflict_do_nothing(index_elements=["market", "ticker"])
            )
            instrument = db.exec(
                select(Instrument).where(Instrument.market == "B3", Instrument.ticker == payload.ticker)
            ).one()
            if payload.instrument_type:
                confirm_type(instrument, payload.instrument_type, user_id)
                db.add(instrument)
            values = {
                "instrument_id": instrument.id,
                "portfolio_id": portfolio.id,
                "investment_account_id": account.id,
                "movement_date": payload.trade_date,
                "quantity": payload.quantity,
                "unit_price": payload.unit_price,
                "fees": payload.fees,
                "movement_type": payload.operation_type,
                "version": version + 1,
                "short_sale": payload.operation_type == "sell" and payload.short_sale,
            }
        changed = db.exec(
            update(Movement)
            .where(
                Movement.id == trade_id,
                Movement.user_id == user_id,
                Movement.version == version,
                Movement.deleted_at.is_(None),
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            raise TradeConflictError(
                "Esta operação foi alterada em outra sessão. Recarregue o histórico antes de tentar novamente."
            )
        db.expire(trade)
        db.refresh(trade)
        _validate_ledger(db, user_id, original_instrument.id)
        if trade.instrument_id != original_instrument.id:
            _validate_ledger(db, user_id, trade.instrument_id)
        if changes_entitlement or (payload and payload.operation_type != json.loads(before)["movement_type"]):
            # Confirmed cash is evidence, not a derived number: keep it and flag
            # affected reconciliations instead of silently rewriting a receipt.
            for affected_id in {original_instrument.id, trade.instrument_id}:
                _review_changed_receipts(db, user_id, affected_id)
                recognize_distributions(db, user_id, affected_id)
        db.add(
            MovementRevision(
                movement_id=trade_id,
                user_id=user_id,
                action="update" if payload else "delete",
                before_snapshot=before,
                after_snapshot=trade.model_dump_json(),
            )
        )
        instrument = db.get(Instrument, trade.instrument_id)
        assert instrument is not None
        result = trade_response(trade, instrument)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def _holding_totals(db: Session, instrument_id: int, trades: list[Movement]) -> tuple[Decimal, Decimal]:
    actions = instrument_actions(db, instrument_id)
    holding = aggregate(replay(trades, actions, date.today()))
    return holding.quantity, holding.cost


@financial_precision()
def stored_instrument_quote(db: Session, ticker: str) -> InstrumentQuoteResponse:
    instrument = db.exec(
        select(Instrument).where(Instrument.market == "B3", Instrument.ticker == ticker.strip().upper())
    ).one_or_none()
    if instrument is None:
        raise ResourceNotFoundError("Ativo não encontrado no catálogo.")
    price, current = latest_instrument_prices(db, instrument.id)
    close, current_price = valuation_prices(db, instrument.id, price, current)
    latest = current_price if current else close
    # A suggestion must fit the existing purchase input's eight decimal places.
    # Stored quotes remain unchanged and retain their original precision.
    rounded = (
        latest.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP) if latest is not None and latest > 0 else None
    )
    suggestion = format(rounded, "f").rstrip("0").rstrip(".") if rounded else None
    return InstrumentQuoteResponse(
        instrument_id=instrument.id,
        ticker=instrument.ticker,
        market=instrument.market,
        currency=instrument.currency,
        current_price=current_price,
        current_price_time=current.quoted_at if current else None,
        last_close=close,
        last_trading_date=price.trading_date if price else None,
        suggested_unit_price=suggestion,
    )


@financial_precision()
def confirm_distribution(db: Session, user_id: int, action_id: int, payload):
    from ..models import DistributionReceiptRevision
    from .analytics import action_fingerprint, instrument_actions, investor_trades

    portfolio = db.get(Portfolio, payload.portfolio_id)
    account = db.get(InvestmentAccount, payload.investment_account_id)
    action = db.get(CorporateAction, action_id)
    if not portfolio or portfolio.user_id != user_id or not account or account.user_id != user_id or not action:
        raise ResourceNotFoundError("Provento não encontrado neste contexto.")
    if action.event_type != "cash_distribution" or action.currency != account.default_currency:
        raise ValueError("Este evento não permite confirmar um recebimento nesta moeda.")
    receiving_account = db.get(InvestmentAccount, payload.receipt_account_id) if payload.receipt_account_id else account
    if not receiving_account or receiving_account.user_id != user_id:
        raise ResourceNotFoundError("Conta de recebimento não encontrada.")
    if receiving_account.default_currency != action.currency:
        raise ValueError("A conta de recebimento deve usar a mesma moeda do provento.")
    groups = eligibility(
        investor_trades(db, user_id, action.instrument_id), instrument_actions(db, action.instrument_id), action
    )
    holding = (groups or {}).get((portfolio.id, account.id))
    if (not holding or holding.quantity <= 0) and not payload.restore_automatic:
        raise ValueError("O histórico não confirma quantidade elegível nesta plataforma e portfólio.")
    credit = db.exec(
        select(CorporateActionCredit).where(
            CorporateActionCredit.corporate_action_id == action_id,
            CorporateActionCredit.portfolio_id == portfolio.id,
            CorporateActionCredit.investment_account_id == account.id,
        )
    ).one_or_none()
    # An empty form date preserves the existing booking date; new receipts use
    # the same payment/ex-date convention as automatic recognition.
    credited_date = payload.credited_date or (credit.credited_date if credit else action.payment_date or action.ex_date)
    if not payload.restore_automatic:
        if credited_date is None:
            raise ValueError("Informe a data do recebimento para este evento.")
        if credited_date > date.today():
            raise ValueError("O recebimento não pode estar no futuro.")
        cutoff = action.eligibility_date or action.ex_date
        if cutoff and credited_date < cutoff:
            raise ValueError("A data de recebimento deve ser posterior à aquisição do direito.")
    before = credit.model_dump_json() if credit else None
    try:
        values = dict(
            credited_date=credited_date,
            gross_amount=payload.gross_amount,
            withholding=payload.withholding,
            amount=payload.net_amount
            if payload.net_amount is not None
            else (payload.gross_amount - payload.withholding if not payload.restore_automatic else Decimal("0")),
            eligible_quantity=holding.quantity if holding else None,
            reconciliation_status="automatic" if payload.restore_automatic else "confirmed",
            event_fingerprint=action_fingerprint(action),
            note=payload.note,
            receipt_account_id=receiving_account.id,
        )
        if payload.restore_automatic:
            if not credit:
                raise TradeConflictError("Recebimento sem ajuste manual.")
            values = dict(reconciliation_status="automatic")
        if credit:
            if credit.version != payload.version:
                raise TradeConflictError("Este recebimento foi alterado. Atualize o histórico antes de confirmar.")
            changed = db.exec(
                update(CorporateActionCredit)
                .where(CorporateActionCredit.id == credit.id, CorporateActionCredit.version == payload.version)
                .values(**values, version=payload.version + 1)
                .execution_options(synchronize_session=False)
            )
            if changed.rowcount != 1:
                raise TradeConflictError("Este recebimento foi alterado. Atualize o histórico.")
            db.expire(credit)
            db.refresh(credit)
        else:
            if payload.version != 0:
                raise TradeConflictError("Recebimento não encontrado. Atualize o histórico.")
            credit = CorporateActionCredit(
                corporate_action_id=action_id,
                portfolio_id=portfolio.id,
                investment_account_id=account.id,
                currency=action.currency,
                **values,
            )
            db.add(credit)
            db.flush()
        if payload.restore_automatic:
            recognize_distributions(db, user_id, action.instrument_id)
            db.refresh(credit)
        audit = credit.model_dump(mode="json")
        amount = source_amount_per_share(action, instrument_actions(db, action.instrument_id, include_superseded=True))
        audit["calculated_gross_amount"] = str(holding.quantity * amount) if holding and amount is not None else None
        audit["source_event"] = action.model_dump(mode="json")
        db.add(
            DistributionReceiptRevision(
                credit_id=credit.id, user_id=user_id, before_snapshot=before, after_snapshot=json.dumps(audit)
            )
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise TradeConflictError("Já existe um recebimento para este evento. Atualize o histórico.") from exc
    except Exception:
        db.rollback()
        raise
