from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.models import BrokerageNote
from tests.conftest import register


def test_brokerage_note_number_is_unique_per_broker(client, app):
    registered = register(client).json()
    account = client.get("/api/portfolio").json()["accounts"][0]

    def note(broker: str) -> BrokerageNote:
        return BrokerageNote(
            user_id=registered["user"]["id"],
            investment_account_id=account["id"],
            broker_tax_id=broker,
            note_number="1001",
            trading_date=date(2025, 3, 10),
            operations_value=Decimal("1000"),
            costs=Decimal("0.30"),
            withholding_tax=Decimal("0"),
            net_amount=Decimal("1000.30"),
            source="test",
        )

    with Session(app.state.database.engine) as db:
        db.add(note("11111111000111"))
        db.add(note("22222222000122"))
        db.commit()
        db.add(note("11111111000111"))
        with pytest.raises(IntegrityError):
            db.commit()
