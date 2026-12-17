from datetime import date, datetime
from decimal import Decimal

from sqlmodel import Session, select

from app.models import CurrentQuote, DailyPrice, Instrument, Movement
from tests.conftest import register


def seed_quote(app, *, close=None, current=None, quoted_at="2026-11-05T14:04:00-03:00"):
    with Session(app.state.database.engine) as db:
        instrument = Instrument(market="B3", ticker="PETR4", currency="BRL")
        db.add(instrument)
        db.flush()
        if close is not None:
            db.add(
                DailyPrice(
                    instrument_id=instrument.id,
                    trading_date=date(2026, 11, 4),
                    close=Decimal(close),
                    currency="BRL",
                    source="yahoo",
                )
            )
        if current is not None:
            db.add(
                CurrentQuote(
                    instrument_id=instrument.id,
                    quoted_at=datetime.fromisoformat(quoted_at),
                    price=Decimal(current),
                    currency="BRL",
                    source="yahoo",
                )
            )
        db.commit()
        return instrument.id


def test_quote_lookup_requires_login_and_does_not_create_unknown_tickers(client, app):
    assert client.get("/api/instruments/quote?ticker=PETR4").status_code == 401
    register(client)
    assert client.get("/api/instruments/quote?ticker=PETR4").status_code == 404
    with Session(app.state.database.engine) as db:
        assert db.exec(select(Instrument)).all() == []
        assert db.exec(select(Movement)).all() == []


def test_cached_intraday_quote_is_suggested_without_changing_source_precision(client, app):
    register(client)
    instrument_id = seed_quote(app, close="35.50", current="35.970001225")
    response = client.get("/api/instruments/quote?ticker=petr4")
    assert response.status_code == 200
    quote = response.json()
    assert quote["instrument_id"] == instrument_id
    assert quote["suggested_unit_price"] == "35.97000123"
    assert Decimal(quote["current_price"]) == Decimal("35.970001225")
    assert quote["current_price_time"] is not None
    with Session(app.state.database.engine) as db:
        assert db.exec(select(CurrentQuote)).one().price == Decimal("35.970001225")
        assert db.exec(select(Movement)).all() == []


def test_more_recent_close_takes_precedence_over_an_old_intraday_quote(client, app):
    register(client)
    seed_quote(app, close="62.61", current="50", quoted_at="2026-11-03T14:04:00-03:00")
    quote = client.get("/api/instruments/quote?ticker=PETR4").json()
    assert quote["suggested_unit_price"] == "62.61"
    assert quote["last_trading_date"] == "2026-11-04"
    assert quote["current_price"] is None


def test_instrument_without_a_quote_has_no_invented_price(client, app):
    register(client)
    seed_quote(app)
    quote = client.get("/api/instruments/quote?ticker=PETR4").json()
    assert quote["suggested_unit_price"] is None
    assert quote["current_price"] is None and quote["last_close"] is None


def test_zero_quote_remains_available_but_is_not_an_invalid_purchase_suggestion(client, app):
    register(client)
    seed_quote(app, current="0")
    quote = client.get("/api/instruments/quote?ticker=PETR4").json()
    assert Decimal(quote["current_price"]) == 0
    assert quote["suggested_unit_price"] is None
