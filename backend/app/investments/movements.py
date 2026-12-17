"""Every movement of the user, of any class, in a period: what an agent
working for the investor reads (/api/movements) to see what is already
recorded before recording more. No screen lists it."""

from __future__ import annotations

from datetime import date

from sqlmodel import Session, select

from ..bank_securities.services import terms_of as bank_terms
from ..core.errors import ResourceNotFoundError
from ..corporate_debt.services import name_of as corporate_name
from ..models import Instrument, InvestmentAccount, Movement, Portfolio
from ..schemas import MovementListItemResponse
from .status import shown_name

# The API segment of each asset class.
SEGMENTS = {
    "equity": "listed",
    "fund": "funds",
    "government_bond": "government-bonds",
    "private_credit": "bank-securities",
    "corporate_bond": "corporate-debt",
    "securitized_credit": "corporate-debt",
}


def movement_name(instrument: Instrument) -> str:
    """The name Investimentos lists the instrument by, not its key."""
    try:
        if instrument.asset_class == "private_credit":
            return bank_terms(instrument).name
        if instrument.asset_class in ("corporate_bond", "securitized_credit"):
            return corporate_name(instrument)
        return shown_name(instrument)
    except LookupError:
        # Without its registry yet: the key is still a name to go by.
        return instrument.ticker


def movements_for_user(
    db: Session,
    user_id: int,
    start: date | None = None,
    end: date | None = None,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
) -> list[MovementListItemResponse]:
    """The movements in the period (both days included), newest first."""
    query = (
        select(Movement, Instrument)
        .join(Instrument, Instrument.id == Movement.instrument_id)
        .where(Movement.user_id == user_id, Movement.deleted_at.is_(None))
    )
    if portfolio_id is not None:
        owned = db.exec(select(Portfolio.id).where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)).first()
        if owned is None:
            raise ResourceNotFoundError("Portfólio não encontrado.")
        query = query.where(Movement.portfolio_id == portfolio_id)
    if investment_account_id is not None:
        owned = db.exec(
            select(InvestmentAccount.id).where(
                InvestmentAccount.id == investment_account_id, InvestmentAccount.user_id == user_id
            )
        ).first()
        if owned is None:
            raise ResourceNotFoundError("Plataforma não encontrada.")
        query = query.where(Movement.investment_account_id == investment_account_id)
    if start is not None:
        query = query.where(Movement.movement_date >= start)
    if end is not None:
        query = query.where(Movement.movement_date <= end)
    rows = db.exec(query.order_by(Movement.movement_date.desc(), Movement.id.desc())).all()
    names: dict[int, str] = {}
    result = []
    for movement, instrument in rows:
        if instrument.asset_class not in SEGMENTS:
            continue
        if instrument.id not in names:
            names[instrument.id] = movement_name(instrument)
        result.append(
            MovementListItemResponse(
                id=movement.id,
                instrument_id=instrument.id,
                asset_class=instrument.asset_class,
                segment=SEGMENTS[instrument.asset_class],
                name=names[instrument.id],
                movement_type=movement.movement_type,
                movement_date=movement.movement_date,
                quantity=movement.quantity,
                unit_price=movement.unit_price,
                fees=movement.fees,
                gross_value=movement.quantity * movement.unit_price,
                portfolio_id=movement.portfolio_id,
                investment_account_id=movement.investment_account_id,
                brokerage_note_id=movement.brokerage_note_id,
                created_at=movement.created_at,
            )
        )
    return result
