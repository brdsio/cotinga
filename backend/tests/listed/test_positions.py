from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete
from sqlmodel import Session

from app.models import CorporateAction, CurrentQuote, DailyPrice
from tests.listed.test_trade_corrections import setup_investment


@pytest.mark.parametrize("intraday,expected_change,expected_value", [(True, "10", "1100"), (False, "20", "1200")])
def test_position_day_change_uses_previous_session_and_matches_details(
    client, app, post_headers, intraday, expected_change, expected_value
):
    trade, payload, _ = setup_investment(client, post_headers, ticker="PETR4")
    instrument_id = trade["instrument_id"]
    today = date.today()
    with Session(app.state.database.engine) as db:
        db.exec(delete(CurrentQuote).where(CurrentQuote.instrument_id == instrument_id))
        db.exec(delete(DailyPrice).where(DailyPrice.instrument_id == instrument_id))
        for day, close in [(today - timedelta(days=1), "100"), (today, "120")]:
            db.add(
                DailyPrice(
                    instrument_id=instrument_id,
                    trading_date=day,
                    close=Decimal(close),
                    currency="BRL",
                    source="fixture",
                    adjustment_basis="unadjusted",
                )
            )
        if intraday:
            db.add(
                CurrentQuote(
                    instrument_id=instrument_id,
                    price=Decimal("110"),
                    quoted_at=datetime.combine(today, time(14), ZoneInfo("America/Sao_Paulo")),
                    currency="BRL",
                    source="fixture",
                )
            )
        db.add(
            CorporateAction(
                instrument_id=instrument_id,
                event_type="cash_distribution",
                distribution_type="dividend",
                source="fixture",
                source_event_id="position-metrics",
                raw_data="{}",
                ex_date=today,
                payment_date=today,
                amount_per_share=Decimal("2"),
                currency="BRL",
            )
        )
        db.commit()
    response = client.get("/api/positions")
    assert response.status_code == 200
    row = next(row for row in response.json() if row["instrument_id"] == instrument_id)
    assert Decimal(row["daily_change"]) == Decimal(expected_change)
    assert Decimal(row["daily_change_percentage"]) == Decimal(expected_change) / 100
    assert row["daily_change_date"] == today.isoformat()
    assert Decimal(row["current_market_value"] if intraday else row["market_value"]) == Decimal(expected_value)
    details = client.get(f"/api/listed/{instrument_id}").json()["history"]["summary"]
    assert Decimal(row["economic_result"]) == Decimal(details["economic_result"])
    assert Decimal(row["net_purchases"]) == Decimal(details["net_purchases"])
    assert Decimal(row["distributions_accounted"]) == Decimal(details["distributions_accounted"]) == 20


def test_position_does_not_invent_daily_change_without_previous_close(client, app, post_headers):
    trade, _, _ = setup_investment(client, post_headers)
    with Session(app.state.database.engine) as db:
        db.exec(delete(DailyPrice).where(DailyPrice.instrument_id == trade["instrument_id"]))
        db.commit()
    row = client.get("/api/positions").json()[0]
    assert row["daily_change"] is None
    assert row["daily_change_percentage"] is None
