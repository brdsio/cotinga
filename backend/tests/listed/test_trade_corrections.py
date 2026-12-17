import json
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlmodel import Session, select

from app.models import CorporateAction, CorporateActionCredit, DailyPrice, Instrument, Movement, MovementRevision
from tests.conftest import register
from tests.listed.test_investments import headers, trade_payload


def setup_investment(client, post_headers, ticker="RBHG"):
    portfolio = register(client).json()["portfolio"]
    accounts = client.get("/api/portfolio").json()["accounts"]
    payload = trade_payload(portfolio["id"], accounts[0]["id"], str(uuid4()))
    payload["ticker"] = ticker
    response = client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    assert response.status_code == 201, response.text
    return response.json(), payload, accounts


def edit_payload(trade, payload, **changes):
    return {
        key: value
        for key, value in {**payload, "version": trade["version"], **changes}.items()
        if key != "submission_id"
    }


def test_corrects_only_selected_trade_and_preserves_global_data(client, app, post_headers):
    first, payload, _ = setup_investment(client, post_headers)
    second = client.post(
        "/api/listed/movements", headers=headers(client, post_headers), json={**payload, "submission_id": str(uuid4())}
    ).json()
    with Session(app.state.database.engine) as db:
        db.add(
            DailyPrice(
                instrument_id=first["instrument_id"],
                trading_date=date(2025, 1, 2),
                close=Decimal("7"),
                currency="BRL",
                source="yahoo",
            )
        )
        db.commit()
    result = client.patch(
        f"/api/listed/movements/{first['id']}",
        headers=headers(client, post_headers),
        json=edit_payload(first, payload, ticker="RBHG11", quantity="20", unit_price="40", fees="2"),
    )
    assert result.status_code == 200, result.text
    saved = result.json()
    positions = {p["ticker"]: p for p in client.get("/api/positions").json()}
    assert Decimal(positions["RBHG"]["quantity"]) == 10
    assert Decimal(positions["RBHG11"]["quantity"]) == 20
    assert Decimal(positions["RBHG11"]["acquisition_cost"]) == 802
    assert Decimal(positions["RBHG"]["last_close"]) == 7
    old = client.get(f"/api/listed/{first['instrument_id']}").json()
    assert [trade["id"] for trade in old["trades"]] == [second["id"]]
    assert client.get(f"/api/listed/{saved['instrument_id']}").json()["trades"][0]["id"] == first["id"]
    with Session(app.state.database.engine) as db:
        revision = db.exec(select(MovementRevision)).one()
        assert json.loads(revision.before_snapshot)["instrument_id"] == first["instrument_id"]
        assert json.loads(revision.after_snapshot)["instrument_id"] == saved["instrument_id"]
        assert len(db.exec(select(Instrument)).all()) == 2


def test_last_trade_correction_removes_old_position(client, post_headers):
    trade, payload, _ = setup_investment(client, post_headers)
    result = client.patch(
        f"/api/listed/movements/{trade['id']}",
        headers=headers(client, post_headers),
        json=edit_payload(trade, payload, ticker="RBHG11"),
    )
    assert result.status_code == 200
    assert [p["ticker"] for p in client.get("/api/positions").json()] == ["RBHG11"]
    assert client.get(f"/api/listed/{result.json()['instrument_id']}").json()["trades"][0]["id"] == trade["id"]


def test_delete_is_recoverable_and_closed_context_explained(client, app, post_headers):
    trade, _, _ = setup_investment(client, post_headers)
    result = client.request(
        "DELETE",
        f"/api/listed/movements/{trade['id']}",
        headers=headers(client, post_headers),
        json={"version": trade["version"]},
    )
    assert result.status_code == 200, result.text
    assert client.get("/api/positions").json() == []
    details = client.get(f"/api/listed/{trade['instrument_id']}").json()
    assert details["position"] is None and details["trades"] == [] and details["deleted_count"] == 1
    with Session(app.state.database.engine) as db:
        assert db.get(Movement, trade["id"]).deleted_at is not None
        assert db.get(Instrument, trade["instrument_id"]) is not None
        revision = db.exec(select(MovementRevision)).one()
        assert revision.action == "delete"
        assert json.loads(revision.before_snapshot)["quantity"] == trade["quantity"]


def test_delete_keeps_other_trades_and_recalculates_splits(client, app, post_headers):
    trade, payload, _ = setup_investment(client, post_headers)
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json={**payload, "submission_id": str(uuid4()), "quantity": "5"},
    )
    with Session(app.state.database.engine) as db:
        db.add(
            CorporateAction(
                instrument_id=trade["instrument_id"],
                event_type="split",
                source="yahoo",
                source_event_id="split",
                effective_date=date(2025, 2, 1),
                ratio_numerator=Decimal("2"),
                ratio_denominator=Decimal("1"),
                raw_data="{}",
            )
        )
        db.commit()
    assert (
        client.request(
            "DELETE", f"/api/listed/movements/{trade['id']}", headers=headers(client, post_headers), json={"version": 1}
        ).status_code
        == 200
    )
    position = client.get("/api/positions").json()[0]
    assert Decimal(position["quantity"]) == 10
    assert Decimal(position["acquisition_cost"]) == Decimal("151.5")


def test_context_filters_and_move_between_owned_accounts_and_portfolios(client, post_headers):
    trade, payload, accounts = setup_investment(client, post_headers)
    other = client.post("/api/portfolios", headers=headers(client, post_headers), json={"name": "Outro"}).json()
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json={
            **payload,
            "submission_id": str(uuid4()),
            "investment_account_id": accounts[1]["id"],
            "portfolio_id": other["id"],
        },
    )
    details = client.get(f"/api/listed/{trade['instrument_id']}").json()
    assert len(details["components"]) == 2
    scoped = client.get(
        f"/api/listed/{trade['instrument_id']}?portfolio_id={trade['portfolio_id']}&investment_account_id={accounts[0]['id']}"
    ).json()
    assert len(scoped["trades"]) == 1
    assert Decimal(scoped["position"]["quantity"]) == 10
    response = client.patch(
        f"/api/listed/movements/{trade['id']}",
        headers=headers(client, post_headers),
        json=edit_payload(trade, payload, portfolio_id=other["id"], investment_account_id=accounts[1]["id"]),
    )
    assert response.status_code == 200
    assert client.get(f"/api/positions?portfolio_id={trade['portfolio_id']}").json() == []
    assert Decimal(client.get(f"/api/positions?portfolio_id={other['id']}").json()[0]["quantity"]) == 20


def test_stale_versions_do_not_overwrite_or_delete_and_csrf_required(client, app, post_headers):
    trade, payload, _ = setup_investment(client, post_headers)
    path = f"/api/listed/movements/{trade['id']}"
    assert client.patch(path, headers=post_headers, json=edit_payload(trade, payload)).status_code == 403
    assert (
        client.patch(
            path, headers=headers(client, post_headers), json=edit_payload(trade, payload, quantity="11")
        ).status_code
        == 200
    )
    assert (
        client.patch(
            path, headers=headers(client, post_headers), json=edit_payload(trade, payload, ticker="TEST4")
        ).status_code
        == 409
    )
    assert client.request("DELETE", path, headers=headers(client, post_headers), json={"version": 1}).status_code == 409
    with Session(app.state.database.engine) as db:
        assert len(db.exec(select(MovementRevision)).all()) == 1
        assert len(db.exec(select(Instrument)).all()) == 1


def test_ownership_and_input_validation(client, post_headers):
    trade, payload, _ = setup_investment(client, post_headers)
    path = f"/api/listed/movements/{trade['id']}"
    for changes in [
        {"quantity": "0"},
        {"quantity": "-1"},
        {"unit_price": "0"},
        {"fees": "-1"},
        {"operation_type": "sell"},
        {"trade_date": (date.today() + timedelta(days=1)).isoformat()},
    ]:
        assert (
            client.patch(
                path, headers=headers(client, post_headers), json=edit_payload(trade, payload, **changes)
            ).status_code
            == 422
        )
    assert register(client, email="other@example.com").status_code == 201
    assert client.get(f"/api/listed/{trade['instrument_id']}").status_code == 404
    assert (
        client.patch(path, headers=headers(client, post_headers), json=edit_payload(trade, payload)).status_code == 404
    )
    assert client.request("DELETE", path, headers=headers(client, post_headers), json={"version": 1}).status_code == 404
    assert client.get(f"/api/listed/{trade['instrument_id']}?portfolio_id={trade['portfolio_id']}").status_code == 404


def test_recorded_credit_is_preserved_and_flagged_after_correction(client, app, post_headers):
    trade, payload, _ = setup_investment(client, post_headers)
    with Session(app.state.database.engine) as db:
        action = CorporateAction(
            instrument_id=trade["instrument_id"],
            event_type="cash_distribution",
            source="yahoo",
            source_event_id="paid",
            ex_date=date(2025, 2, 1),
            amount_per_share=Decimal("1"),
            currency="BRL",
            raw_data="{}",
        )
        db.add(action)
        db.flush()
        db.add(
            CorporateActionCredit(
                corporate_action_id=action.id,
                portfolio_id=trade["portfolio_id"],
                investment_account_id=trade["investment_account_id"],
                credited_date=date(2025, 2, 2),
                amount=Decimal("10"),
                eligible_quantity=Decimal("10"),
                currency="BRL",
            )
        )
        db.commit()
    response = client.patch(
        f"/api/listed/movements/{trade['id']}",
        headers=headers(client, post_headers),
        json=edit_payload(trade, payload, ticker="RBHG11"),
    )
    assert response.status_code == 200
    with Session(app.state.database.engine) as db:
        credit = db.exec(select(CorporateActionCredit)).one()
        assert credit.amount == 10 and credit.reconciliation_status == "needs_review"
        assert len(db.exec(select(MovementRevision)).all()) == 1
    old = client.get(f"/api/listed/{trade['instrument_id']}").json()
    assert old["history"]["summary"]["distributions_received"] == "10"
    assert old["history"]["events"][0]["status"] == "needs_review"


def test_history_order_is_date_descending_then_id_descending(client, post_headers):
    trade, payload, _ = setup_investment(client, post_headers)
    newer = client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json={**payload, "submission_id": str(uuid4()), "trade_date": "2025-01-03"},
    ).json()
    same_day = client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json={**payload, "submission_id": str(uuid4()), "trade_date": "2025-01-03"},
    ).json()
    details = client.get(f"/api/listed/{trade['instrument_id']}").json()
    assert [item["id"] for item in details["trades"]] == [same_day["id"], newer["id"], trade["id"]]


def test_deleted_submission_cannot_be_replayed_as_a_successful_new_purchase(client, post_headers):
    trade, payload, _ = setup_investment(client, post_headers)
    assert (
        client.request(
            "DELETE", f"/api/listed/movements/{trade['id']}", headers=headers(client, post_headers), json={"version": 1}
        ).status_code
        == 200
    )
    response = client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    assert response.status_code == 409
    assert client.get("/api/positions").json() == []


def test_owned_operation_cannot_be_moved_into_another_users_context(client, app, post_headers):
    trade, payload, _ = setup_investment(client, post_headers)
    other = register(client, email="other@example.com").json()
    other_account = client.get("/api/portfolio").json()["accounts"][0]
    client.post("/api/auth/login", headers=post_headers, json={"email": "ana@example.com", "password": "senha-segura"})
    for changes in [{"portfolio_id": other["portfolio"]["id"]}, {"investment_account_id": other_account["id"]}]:
        response = client.patch(
            f"/api/listed/movements/{trade['id']}",
            headers=headers(client, post_headers),
            json=edit_payload(trade, payload, **changes),
        )
        assert response.status_code == 404
    with Session(app.state.database.engine) as db:
        assert db.get(Movement, trade["id"]).version == 1
        assert db.exec(select(MovementRevision)).all() == []
