"""The movements of every class in a period, newest first (/api/movements)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from sqlmodel import Session, select

from app.models import Instrument, Movement, User
from tests.conftest import register


def record(db: Session, user_id: int, portfolio_id: int, account_id: int, instrument: Instrument, day: str, **values):
    movement = Movement(
        user_id=user_id,
        instrument_id=instrument.id,
        portfolio_id=portfolio_id,
        investment_account_id=account_id,
        submission_id=str(uuid4()),
        movement_date=date.fromisoformat(day),
        movement_type=values.get("movement_type", "buy"),
        quantity=Decimal(values.get("quantity", "10")),
        unit_price=Decimal(values.get("unit_price", "20")),
        fees=Decimal(values.get("fees", "0")),
    )
    db.add(movement)
    return movement


def test_lists_the_movements_of_the_period_newest_first_with_the_class_and_its_name(client, app):
    user = register(client).json()
    portfolio = user["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    with Session(app.state.database.engine) as db:
        stock = Instrument(market="B3", ticker="ABCD3", asset_class="equity")
        bond = Instrument(
            market="TESOURO",
            ticker="LTN-20300101",
            asset_class="government_bond",
            metadata_json='{"bond_type": "Tesouro Prefixado", "maturity": "2030-01-01"}',
        )
        unregistered = Instrument(market="TESOURO", ticker="LTN-20320101", asset_class="government_bond")
        db.add(stock)
        db.add(bond)
        db.add(unregistered)
        db.commit()
        user_id = db.exec(select(User.id)).one()
        place = (user_id, portfolio["id"], account["id"])
        record(db, *place, stock, "2026-11-28")
        record(db, *place, stock, "2026-12-01", movement_type="sell", quantity="4", unit_price="25", fees="1.5")
        record(db, *place, bond, "2026-12-02", movement_type="bond_purchase", quantity="0.5", unit_price="800")
        record(db, *place, unregistered, "2026-11-01", movement_type="bond_purchase")
        deleted = record(db, *place, stock, "2026-12-02")
        deleted.deleted_at = datetime.now(UTC)
        db.commit()

    december = client.get("/api/movements", params={"start": "2026-12-01", "end": "2026-12-31"})
    assert december.status_code == 200, december.text
    items = december.json()
    assert [(item["movement_date"], item["segment"], item["movement_type"]) for item in items] == [
        ("2026-12-02", "government-bonds", "bond_purchase"),
        ("2026-12-01", "listed", "sell"),
    ]
    assert items[1]["name"] == "ABCD3"
    assert (items[0]["asset_class"], items[0]["name"]) == ("government_bond", "Tesouro Prefixado 2030")
    assert items[1]["gross_value"] == "100"
    assert [item["movement_date"] for item in client.get("/api/movements").json()] == [
        "2026-12-02",
        "2026-12-01",
        "2026-11-28",
        "2026-11-01",
    ]
    # A bond still without its registry goes by its key.
    assert client.get("/api/movements", params={"end": "2026-11-01"}).json()[0]["name"] == "LTN-20320101"
    assert client.get("/api/movements", params={"portfolio_id": portfolio["id"]}).status_code == 200


def test_refuses_a_period_backwards_and_a_portfolio_of_someone_else(client):
    register(client)
    assert client.get("/api/movements", params={"start": "2026-12-02", "end": "2026-12-01"}).status_code == 422
    assert client.get("/api/movements", params={"portfolio_id": 999}).status_code == 404
    assert client.get("/api/movements", params={"investment_account_id": 999}).status_code == 404
