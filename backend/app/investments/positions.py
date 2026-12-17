"""What the investor holds, across asset classes: open positions, closed
ones and the instruments anyone still holds.

Each class works out its own (``listed.positions``, ``funds.services``...);
this module puts them together, in the order Investimentos lists them, and
gives a closed position the time-weighted return of its page."""

from __future__ import annotations

from datetime import date

from sqlmodel import Session, select

from ..bank_securities.services import bank_closed_positions, bank_positions
from ..core.decimals import financial_precision
from ..corporate_debt.services import corporate_closed_positions, corporate_positions
from ..funds.services import fund_closed_positions, fund_positions
from ..government_bonds.services import bond_closed_positions, bond_positions
from ..listed.positions import closed_instruments, listed_closed_positions, listed_positions
from ..models import CorporateAction, CorporateActionCredit, Portfolio, User
from ..schemas import ClosedPositionResponse, PositionResponse
from .evolution import instrument_returns


@financial_precision()
def positions_for_user(
    db: Session,
    user_id: int,
    portfolio_id: int | None = None,
    investment_account_id: int | None = None,
    instrument_id: int | None = None,
) -> list[PositionResponse]:
    """Open positions of every class in the scope: listed first, then funds,
    Tesouro Direto, bank titles and corporate debt."""
    scope = (db, user_id, portfolio_id, investment_account_id, instrument_id)
    result = listed_positions(*scope)
    result += fund_positions(*scope)
    result += bond_positions(*scope)
    result += bank_positions(*scope)
    result += corporate_positions(*scope)
    db.commit()
    return result


def held_instruments(db: Session) -> set[int]:
    """The instruments someone holds a position in: the update queue takes
    them before the ones everybody sold."""
    held: set[int] = set()
    for user_id in db.exec(select(User.id)).all():
        held.update(position.instrument_id for position in positions_for_user(db, user_id))
    return held


def has_closed_positions(db: Session, user_id: int, portfolio_id: int | None = None) -> bool:
    """Whether any position of the scope is closed: stops at the first one."""
    if next(closed_instruments(db, user_id, portfolio_id), None) is not None:
        return True
    return (
        bool(fund_closed_positions(db, user_id, portfolio_id))
        or bool(bond_closed_positions(db, user_id, portfolio_id))
        or bool(bank_closed_positions(db, user_id, portfolio_id))
        or bool(corporate_closed_positions(db, user_id, portfolio_id))
    )


@financial_precision()
def closed_positions_for_user(
    db: Session, user_id: int, portfolio_id: int | None = None
) -> list[ClosedPositionResponse]:
    """Closed positions of every class, the most recently closed first, each
    with its time-weighted return after tax."""
    closed = listed_closed_positions(db, user_id, portfolio_id)
    closed += fund_closed_positions(db, user_id, portfolio_id)
    closed += bond_closed_positions(db, user_id, portfolio_id)
    closed += bank_closed_positions(db, user_id, portfolio_id)
    closed += corporate_closed_positions(db, user_id, portfolio_id)
    # A closed position earns nothing after its last operation: its return is
    # worked out up to it (or to a receipt booked later without an ex-date),
    # not over every session since, which made this list take seconds.
    portfolios = select(Portfolio.id).where(Portfolio.user_id == user_id)
    if portfolio_id is not None:
        portfolios = portfolios.where(Portfolio.id == portfolio_id)
    receipts: dict[int, date] = {}
    for instrument_id, ex_date, credited_date in db.exec(
        select(CorporateAction.instrument_id, CorporateAction.ex_date, CorporateActionCredit.credited_date)
        .join(CorporateAction, CorporateAction.id == CorporateActionCredit.corporate_action_id)
        .where(CorporateActionCredit.portfolio_id.in_(portfolios))
    ).all():
        day = ex_date or credited_date
        receipts[instrument_id] = max(day, receipts.get(instrument_id, day))
    for item in closed:
        # Time-weighted and after the tax withheld, the same as the
        # investment's page. A short has no capital at work to weigh: its
        # percentage stays over the sale.
        if item.result_percentage is None and not item.short and item.currency == "BRL":
            through = max(item.closed_on, receipts.get(item.instrument_id, item.closed_on))
            item.result_percentage = instrument_returns(
                db, user_id, item.instrument_id, portfolio_id, today=min(through, date.today())
            )[1]
    return sorted(closed, key=lambda item: (item.closed_on, item.ticker), reverse=True)
