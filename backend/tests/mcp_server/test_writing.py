"""A conversation changes the portfolio in two steps: the tool prepares and
shows, and only the confirmation saves, once and exactly what was shown."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlmodel import Session, select

from app.mcp_server.server import build_server
from app.mcp_server.sources import Sources
from app.models import Instrument, MarketDataSync, Movement, MovementRevision
from tests.conftest import register
from tests.funds.test_funds import FUND, funds  # noqa: F401 - the fixture
from tests.listed.test_trade_corrections import setup_investment
from tests.mcp_server.test_server import answer, call, tools, user_id


@pytest.fixture
def investor(client, app):
    """Ana's server, portfolio and account."""
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    sources = Sources(funds=app.state.runtime.fund_data)
    server = build_server(app.state.database, user_id(app, "ana@example.com"), sources)
    return server, {"portfolio_id": portfolio, "investment_account_id": account}


def movements(app) -> list[Movement]:
    with Session(app.state.database.engine) as db:
        return list(db.exec(select(Movement).where(Movement.deleted_at.is_(None)).order_by(Movement.id)).all())


def trade(scope: dict, **values) -> dict:
    base = {"ticker": "PETR4", "trade_date": "2025-01-02", "quantity": "10", "unit_price": "30", "fees": "1.5"}
    return {"movement": scope | base | values}


def fund(scope: dict, **values) -> dict:
    base = {
        "product": "fund",
        "fund_key": FUND,
        "movement_type": "subscription",
        "movement_date": "2024-01-02",
        "quota": "1",
        "amount": "1000",
    }
    return {"movement": scope | base | values}


def confirm(server, *changes: dict) -> list[dict]:
    return answer(call(server, "confirm_changes", {"change_ids": [item["change_id"] for item in changes]}))["result"]


def recorded(server, tool: str, arguments: dict) -> dict:
    [saved] = confirm(server, answer(call(server, tool, arguments)))
    assert saved["status"] == "saved", saved
    return saved["record"]


def refused(server, tool: str, arguments: dict) -> str:
    result = call(server, tool, arguments)
    assert result.is_error, result.structured_content
    return result.content[0].text


def test_only_the_confirmation_writes(app):
    listed = tools(build_server(app.state.database, 1))
    assert [name for name, tool in listed.items() if not tool.annotations.read_only_hint] == ["confirm_changes"]
    assert listed["confirm_changes"].annotations.destructive_hint is True


def test_preparing_saves_nothing_and_confirming_saves_once(investor, app):
    server, scope = investor
    change = answer(call(server, "record_listed_trade", trade(scope)))
    assert change["saved"] is False and change["before"] is None
    assert "id" not in change["after"] and Decimal(change["after"]["total_disbursement"]) == Decimal("301.5")
    assert Decimal(change["position_after"]["quantity"]) == 10
    with Session(app.state.database.engine) as db:
        assert db.exec(select(Movement)).all() == []
        assert db.exec(select(Instrument).where(Instrument.ticker == "PETR4")).all() == []

    [saved] = confirm(server, change)
    assert saved["status"] == "saved"
    assert confirm(server, change) == [saved]
    assert [item.id for item in movements(app)] == [saved["record"]["id"]]


def test_an_edit_shows_before_and_after_and_a_deletion_the_position_left(investor, app):
    server, scope = investor
    first = recorded(server, "record_listed_trade", trade(scope))
    target = {"movement_id": first["id"], "version": first["version"]}
    edit = answer(call(server, "edit_listed_trade", target | trade(scope, quantity="20")))
    assert (Decimal(edit["before"]["quantity"]), Decimal(edit["after"]["quantity"])) == (10, 20)
    assert movements(app)[0].quantity == 10
    [saved] = confirm(server, edit)
    assert movements(app)[0].quantity == 20

    # The version of before the edit: changed since.
    assert "alterada em outra sessão" in refused(server, "delete_movement", target)
    removal = answer(call(server, "delete_movement", target | {"version": saved["record"]["version"]}))
    assert removal["after"] is None and removal["position_after"] is None
    assert len(movements(app)) == 1
    confirm(server, removal)
    assert movements(app) == []
    with Session(app.state.database.engine) as db:
        assert [item.action for item in db.exec(select(MovementRevision)).all()] == ["update", "delete"]


def test_warns_of_the_same_operation_and_asks_for_a_short_sale(investor):
    server, scope = investor
    first = recorded(server, "record_listed_trade", trade(scope))
    [warning] = answer(call(server, "record_listed_trade", trade(scope)))["warnings"]
    assert f"id {first['id']}" in warning
    assert answer(call(server, "record_listed_trade", trade(scope, quantity="11")))["warnings"] == []
    sale = trade(scope, operation_type="sell", quantity="50")
    assert "`short_sale`" in refused(server, "record_listed_trade", sale)
    assert not call(
        server, "record_listed_trade", trade(scope, operation_type="sell", quantity="50", short_sale=True)
    ).is_error


def test_refuses_to_save_what_was_not_shown(investor, app, funds):  # noqa: F811
    server, scope = investor
    recorded(server, "record_fund_movement", fund(scope))
    redemption = fund(scope, movement_type="redemption", movement_date="2024-02-01", amount=None, redeem_all=True)
    everything = answer(call(server, "record_fund_movement", redemption))
    assert Decimal(everything["after"]["quantity"]) == 1000
    # Another application in between: "all" is no longer what was shown.
    recorded(server, "record_fund_movement", fund(scope, movement_date="2024-01-03"))
    [answered] = confirm(server, everything)
    assert answered["status"] == "failed" and "Prepare de novo" in answered["message"]
    assert len(movements(app)) == 2


def test_the_first_failure_stops_the_rest(investor, app):
    server, scope = investor
    good = answer(call(server, "record_listed_trade", trade(scope)))
    late = answer(call(server, "record_listed_trade", trade(scope, ticker="VALE3")))
    answered = confirm(server, good, {"change_id": "desconhecida"}, late)
    assert [item["status"] for item in answered] == ["saved", "failed", "not_attempted"]
    assert len(movements(app)) == 1


def test_a_fund_is_found_and_its_tax_table_changed(client, investor, app, funds):  # noqa: F811
    server, scope = investor
    [found] = answer(call(server, "search_funds", {"query": "alfa"}))["result"]
    price = answer(call(server, "reference_price", {"kind": "fund", "key": found["key"], "day": "2024-01-03"}))
    assert (price["day"], price["price"]) == ("2024-01-03", "1.0004")
    saved = recorded(server, "record_fund_movement", fund(scope, fund_key=found["key"]))
    terms = {"instrument_id": saved["instrument_id"], "terms": {"tax_regime": "equity"}}
    change = answer(call(server, "set_fund_tax_regime", terms))
    assert (change["before"], change["after"]) == ({"tax_regime": "long_term"}, {"tax_regime": "equity"})
    url = f"/api/funds/{saved['instrument_id']}"
    assert client.get(url).json()["tax_regime"] == "long_term"
    confirm(server, change)
    assert client.get(url).json()["tax_regime"] == "equity"


def test_portfolios_and_accounts(investor, client):
    server, scope = investor
    recorded(server, "create_portfolio", {"portfolio": {"name": "Bia"}})
    assert "Já existe um portfólio" in refused(server, "create_portfolio", {"portfolio": {"name": "Bia"}})
    recorded(server, "rename_portfolio", {"portfolio_id": scope["portfolio_id"], "portfolio": {"name": "Ana"}})
    new = {"institution_name": "Banco Novo", "default_currency": "BRL", "nickname": "Antiga"}
    account = recorded(server, "create_account", {"account": new})
    edited = recorded(server, "edit_account", {"account_id": account["id"], "account": {"nickname": "Nova"}})
    assert (edited["institution"], edited["nickname"], edited["currency"]) == ("Banco Novo", "Nova", "BRL")
    assert {item["name"] for item in client.get("/api/portfolio").json()["portfolios"]} == {"Ana", "Bia"}


def test_never_changes_what_is_someone_elses(client, app, post_headers):
    saved, payload, _ = setup_investment(client, post_headers)
    client.post("/api/auth/logout", headers=post_headers)
    register(client, email="bia@example.com", name="Bia Souza")
    server = build_server(app.state.database, user_id(app, "bia@example.com"))
    scope = {key: payload[key] for key in ("portfolio_id", "investment_account_id")}
    target = {"movement_id": saved["id"], "version": 1}
    assert "não encontrada" in refused(server, "delete_movement", target)
    assert "não encontrada" in refused(server, "edit_listed_trade", target | trade(scope))
    assert "Portfólio não encontrado" in refused(server, "record_listed_trade", trade(scope))
    rename = {"portfolio_id": scope["portfolio_id"], "portfolio": {"name": "Meu"}}
    assert "Portfólio não encontrado" in refused(server, "rename_portfolio", rename)


def test_the_app_fetches_the_prices_of_what_was_recorded(investor, app, monkeypatch):
    _, scope = investor
    runtime = app.state.runtime
    server = build_server(app.state.database, user_id(app, "ana@example.com"), Sources(sync_enabled=True))
    record = recorded(server, "record_listed_trade", trade(scope))
    queued: list[tuple] = []
    monkeypatch.setattr(runtime.refresh_queue, "enqueue", lambda items: queued.extend(items) or len(queued))
    runtime.queue_external_syncs()
    assert queued == [(record["instrument_id"], "sync", "open")]
    # Asked once, and never what this process already has on its way.
    assert runtime.queue_external_syncs() == 0
    runtime.picked_up.clear()
    runtime.scheduled.add(record["instrument_id"])
    assert runtime.queue_external_syncs() == 0
    with Session(app.state.database.engine) as db:
        assert db.exec(select(MarketDataSync.status)).one() == "pending"
