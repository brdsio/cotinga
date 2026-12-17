from __future__ import annotations

import base64
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlmodel import Session, select

from app.listed.ledger import ShortSaleRequired, aggregate, replay
from app.models import Movement
from tests.conftest import ORIGIN, register
from tests.listed.test_investments import headers, trade_payload
from tests.sinacor_factory import Deal, Note, note_pdf

D = Decimal
BASE = {"Origin": ORIGIN, "Content-Type": "application/json"}


def move(day, kind, quantity, price, fees="0", short=False, id=1):
    return Movement(
        id=id,
        user_id=1,
        instrument_id=1,
        portfolio_id=1,
        investment_account_id=1,
        submission_id=str(uuid4()),
        movement_date=date.fromisoformat(day),
        movement_type=kind,
        quantity=D(quantity),
        unit_price=D(price),
        fees=D(fees),
        short_sale=short,
    )


def holding(*movements):
    return aggregate(replay(list(movements), [], date(2026, 1, 1)))


def test_unconfirmed_sale_below_zero_is_refused():
    with pytest.raises(ShortSaleRequired, match="nenhuma unidade"):
        holding(move("2025-01-02", "sell", "100", "10"))
    with pytest.raises(ShortSaleRequired, match="50 unidades"):
        holding(move("2025-01-02", "buy", "50", "10", id=1), move("2025-01-03", "sell", "100", "10", id=2))


def test_short_cost_is_minus_net_proceeds_and_cover_realizes():
    opened = holding(move("2025-01-02", "sell", "100", "10", fees="2", short=True))
    assert (opened.quantity, opened.cost, opened.realized) == (-100, D("-998"), 0)
    # Buy back 40 at 8 + 1 fee: proceeds share 399.20 minus 321 paid.
    partly = holding(
        move("2025-01-02", "sell", "100", "10", fees="2", short=True, id=1),
        move("2025-01-03", "buy", "40", "8", fees="1", id=2),
    )
    assert partly.quantity == -60 and partly.cost == D("-598.8") and partly.realized == D("78.2")


def test_buy_beyond_the_short_covers_then_goes_long():
    result = holding(
        move("2025-01-02", "sell", "100", "10", short=True, id=1), move("2025-01-03", "buy", "150", "8", id=2)
    )
    assert result.quantity == 50 and result.cost == D("400") and result.realized == D("200")


def test_sale_beyond_long_closes_then_opens_confirmed_short():
    result = holding(
        move("2025-01-02", "buy", "100", "10", id=1), move("2025-01-03", "sell", "150", "12", short=True, id=2)
    )
    assert result.quantity == -50 and result.cost == D("-600") and result.realized == D("200")


def test_api_asks_to_confirm_then_reports_short_position(client, post_headers):
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    payload = {**trade_payload(portfolio["id"], account["id"], str(uuid4())), "operation_type": "sell"}
    refused = client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "short_sale_required"
    assert refused.json()["detail"]["available"] == "0"
    created = client.post(
        "/api/listed/movements", headers=headers(client, post_headers), json={**payload, "short_sale": True}
    )
    assert created.status_code == 201 and created.json()["short_sale"] is True
    [position] = client.get("/api/positions").json()
    # 10 sold at 30.00 with 1.50 fees.
    assert D(position["quantity"]) == -10 and D(position["acquisition_cost"]) == D("-298.5")
    assert client.get("/api/positions/closed").json() == []
    assert client.get("/api/positions/closed/exists").json() == {"exists": False}
    # With no purchase, the history still starts at the short sale.
    history = client.get(f"/api/listed/{position['instrument_id']}").json()["history"]
    assert history["first_purchase_date"] == payload["trade_date"]
    assert [D(point["quantity"]) for point in history["points"]] == [-10]


def test_closed_positions_list_long_and_covered_short(client, post_headers):
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    send = headers(client, post_headers)
    base = trade_payload(portfolio["id"], account["id"], "x")
    for extra in (
        {"trade_date": "2025-01-02"},
        {"trade_date": "2025-01-03", "operation_type": "sell", "unit_price": "33.00"},
    ):
        assert (
            client.post(
                "/api/listed/movements", headers=send, json={**base, **extra, "submission_id": str(uuid4())}
            ).status_code
            == 201
        )
    other = {**base, "ticker": "VALE3"}
    for extra in (
        {"trade_date": "2025-02-03", "operation_type": "sell", "short_sale": True},
        {"trade_date": "2025-02-04", "unit_price": "28.00"},
    ):
        assert (
            client.post(
                "/api/listed/movements", headers=send, json={**other, **extra, "submission_id": str(uuid4())}
            ).status_code
            == 201
        )
    assert client.get("/api/positions").json() == []
    closed = {item["ticker"]: item for item in client.get("/api/positions/closed").json()}
    assert [item for item in closed] == ["VALE3", "PETR4"]
    assert client.get("/api/positions/closed/exists").json() == {"exists": True}
    assert client.get("/api/positions/closed/exists?portfolio_id=999999").status_code == 404
    # Bought 10 x 30 + 1.50, sold 10 x 33 - 1.50.
    assert D(closed["PETR4"]["purchases"]) == D("301.5") and D(closed["PETR4"]["sales"]) == D("328.5")
    assert D(closed["PETR4"]["result"]) == D("27") and closed["PETR4"]["closed_on"] == "2025-01-03"
    assert closed["PETR4"]["opened_on"] == "2025-01-02"
    assert D(closed["PETR4"]["average_purchase_price"]) == D("30.15") and D(closed["PETR4"]["average_sale_price"]) == D(
        "32.85"
    )
    # Shorted at 30 (298.50 net), bought back at 28 (281.50).
    assert D(closed["VALE3"]["result"]) == D("17")
    # The percentage base: the purchase of a long, the sale of a short.
    assert closed["PETR4"]["short"] is False and closed["VALE3"]["short"] is True


def test_note_import_asks_before_opening_a_short(client, app):
    registered = register(client).json()
    send = headers(client, BASE)
    document = note_pdf(Note([Deal("V", "ABCD3 ON", 100, "10.00")], broker_tax_id="43.815.158/0001-22"))
    body = {
        "files": [{"name": "nota.pdf", "document": base64.b64encode(document).decode()}],
        "portfolio_id": registered["portfolio"]["id"],
    }
    refused = client.post("/api/brokerage-notes", headers=send, json=body)
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "short_sale_required"
    message = refused.json()["detail"]["message"]
    assert message.startswith("Você não tinha ABCD3 neste portfólio e corretora em ")
    assert "A venda de 100 abre uma posição vendida até a recompra." in message
    assert message.endswith("ou importe como venda a descoberto.")
    imported = client.post("/api/brokerage-notes", headers=send, json={**body, "allow_short_sales": True})
    assert imported.status_code == 201, imported.text
    with Session(app.state.database.engine) as db:
        assert db.exec(select(Movement)).one().short_sale is True
    assert D(client.get("/api/positions").json()[0]["quantity"]) == -100


def test_earlier_purchase_recorded_later_turns_short_sale_into_plain_sale(client, app, post_headers):
    # Notes imported out of order: the sale arrives first, confirmed as short.
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    send = headers(client, post_headers)
    base = trade_payload(portfolio["id"], account["id"], "x")
    sale = client.post(
        "/api/listed/movements",
        headers=send,
        json={
            **base,
            "submission_id": str(uuid4()),
            "trade_date": "2025-02-03",
            "operation_type": "sell",
            "short_sale": True,
        },
    ).json()
    assert sale["short_sale"] is True
    purchase = client.post("/api/listed/movements", headers=send, json={**base, "submission_id": str(uuid4())}).json()
    with Session(app.state.database.engine) as db:
        assert db.get(Movement, sale["id"]).short_sale is False
    # Removing that purchase asks again instead of silently reopening a short.
    removed = client.request(
        "DELETE", f"/api/listed/movements/{purchase['id']}", headers=send, json={"version": purchase["version"]}
    )
    assert removed.status_code == 422 and removed.json()["detail"]["code"] == "short_sale_required"
