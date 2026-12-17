"""Instruments of one security across a B3 ticker change become one."""

from datetime import date
from decimal import Decimal as D

from sqlmodel import Session, select

from app.market.instrument_merge import merge_renamed_instruments
from app.models import CorporateAction, CorporateActionCredit, DailyPrice, Instrument, ListedSecurity, Movement
from tests.market.test_official_distributions import hold


def listed(db, ticker, isin, first, last, successor=None):
    db.add(
        ListedSecurity(
            market="B3",
            ticker=ticker,
            isin=isin,
            name="FII FICT",
            specification="CI",
            bdi="12",
            first_trade_date=first,
            last_trade_date=last,
            first_close=D("80"),
            last_close=D("80"),
            successor_ticker=successor,
            successor_basis="inferred" if successor else None,
        )
    )


def old_code_trade(db, like: Movement, ticker: str) -> int:
    instrument = Instrument(market="B3", ticker=ticker, currency="BRL", instrument_type="FII")
    db.add(instrument)
    db.flush()
    db.add(
        Movement(
            user_id=like.user_id,
            instrument_id=instrument.id,
            portfolio_id=like.portfolio_id,
            investment_account_id=like.investment_account_id,
            submission_id="old-code",
            movement_date=date(2020, 6, 9),
            movement_type="buy",
            quantity=D("29"),
            unit_price=D("80"),
            fees=D("0.70"),
        )
    )
    # Derived from the old code alone: dropped, the current code's sync rebuilds it.
    db.add(
        DailyPrice(
            instrument_id=instrument.id,
            trading_date=date(2020, 6, 9),
            close=D("80"),
            currency="BRL",
            source="b3_cotahist",
            adjustment_basis="unadjusted",
            raw_data="{}",
        )
    )
    action = CorporateAction(
        instrument_id=instrument.id,
        event_type="cash_distribution",
        source="b3_notice",
        source_event_id="x",
        ex_date=date(2025, 12, 1),
        amount_per_share=D("1"),
        currency="BRL",
        raw_data="{}",
    )
    db.add(action)
    db.flush()
    db.add(
        CorporateActionCredit(
            corporate_action_id=action.id,
            portfolio_id=like.portfolio_id,
            investment_account_id=like.investment_account_id,
            credited_date=date(2025, 12, 1),
            amount=D("29"),
            currency="BRL",
            reconciliation_status="automatic",
        )
    )
    return instrument.id


def test_the_old_code_trades_move_to_the_current_code_instrument(client, app, post_headers):
    current_id = hold(client, app, post_headers, "FICT11", "BRFICTCTF002", kind="FII", day="2023-05-12")
    with Session(app.state.database.engine) as db:
        db.exec(select(ListedSecurity)).one().successor_ticker = None
        listed(db, "FICO11", "BRFICOCTF009", date(2019, 12, 27), date(2021, 9, 14), successor="FICT11")
        like = db.exec(select(Movement)).one()
        old_id = old_code_trade(db, like, "FICO11")
        db.commit()
    assert merge_renamed_instruments(app.state.database) == {old_id: current_id}
    with Session(app.state.database.engine) as db:
        assert db.get(Instrument, old_id) is None
        assert sorted(m.instrument_id for m in db.exec(select(Movement)).all()) == [current_id, current_id]
        assert db.exec(select(CorporateAction).where(CorporateAction.instrument_id == old_id)).all() == []
        assert db.exec(select(DailyPrice).where(DailyPrice.instrument_id == old_id)).all() == []
    assert merge_renamed_instruments(app.state.database) == {}  # Nothing left to merge.


def test_an_old_code_alone_takes_the_current_code(client, app, post_headers):
    instrument_id = hold(client, app, post_headers, "FICO11", "BRFICOCTF009", kind="FII", day="2020-06-09")
    with Session(app.state.database.engine) as db:
        db.exec(select(ListedSecurity)).one().successor_ticker = "FICT11"
        listed(db, "FICT11", "BRFICTCTF002", date(2021, 9, 15), date(2026, 11, 13))
        db.commit()
    assert merge_renamed_instruments(app.state.database) == {instrument_id: instrument_id}
    with Session(app.state.database.engine) as db:
        assert db.get(Instrument, instrument_id).ticker == "FICT11"


def test_a_receipt_the_investor_confirmed_keeps_the_instruments_apart(client, app, post_headers):
    current_id = hold(client, app, post_headers, "FICT11", "BRFICTCTF002", kind="FII", day="2023-05-12")
    with Session(app.state.database.engine) as db:
        listed(db, "FICO11", "BRFICOCTF009", date(2019, 12, 27), date(2021, 9, 14), successor="FICT11")
        old_id = old_code_trade(db, db.exec(select(Movement)).one(), "FICO11")
        db.exec(select(CorporateActionCredit)).one().reconciliation_status = "confirmed"
        db.commit()
    assert merge_renamed_instruments(app.state.database) == {}
    with Session(app.state.database.engine) as db:
        assert db.get(Instrument, old_id) is not None and current_id
