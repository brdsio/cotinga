"""The MCP server answers a conversation with the investor's own portfolio,
through the same services as the screens, and never with someone else's."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from mcp import Client
from sqlmodel import Session, select

from app.mcp_server.investor import InvestorNotFound, investor_id
from app.mcp_server.server import build_server, condense_evolution
from app.models import User
from app.schemas import PortfolioEvolutionPoint, PortfolioEvolutionResponse
from tests.conftest import register
from tests.listed.test_trade_corrections import setup_investment


def call(server, name: str, arguments: dict | None = None):
    async def run():
        async with Client(server) as client:
            return await client.call_tool(name, arguments or {})

    return asyncio.run(run())


def tools(server) -> dict:
    async def run():
        async with Client(server) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}

    return asyncio.run(run())


def answer(result):
    assert not result.is_error, result.content
    return result.structured_content


def user_id(app, email: str) -> int:
    with Session(app.state.database.engine) as db:
        return db.exec(select(User.id).where(User.email == email)).one()


def test_read_only_leaves_out_what_changes_the_portfolio(app):
    listed = tools(build_server(app.state.database, 1, read_only=True))
    assert {
        "portfolios",
        "positions",
        "closed_positions",
        "movements",
        "investment_details",
        "allocation",
        "liquidity",
        "guarantees",
        "income_tax",
        "portfolio_evolution",
        "benchmark_changes",
    } == set(listed)
    for tool in listed.values():
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False


def test_a_conversation_reads_the_position_and_the_details_of_a_trade(client, app, post_headers):
    trade, payload, _ = setup_investment(client, post_headers, ticker="PETR4")
    server = build_server(app.state.database, user_id(app, "ana@example.com"))

    overview = answer(call(server, "portfolios"))
    assert overview["investor"] == "Ana Lima"
    assert [item["id"] for item in overview["portfolios"]] == [payload["portfolio_id"]]

    positions = answer(call(server, "positions"))["result"]
    assert [(item["instrument_id"], item["ticker"]) for item in positions] == [(trade["instrument_id"], "PETR4")]
    assert Decimal(positions[0]["quantity"]) == Decimal(payload["quantity"])

    movements = answer(call(server, "movements", {"start": payload["trade_date"]}))["result"]
    assert [item["instrument_id"] for item in movements] == [trade["instrument_id"]]

    details = answer(call(server, "investment_details", {"instrument_id": trade["instrument_id"]}))["result"]
    assert details["ticker"] == "PETR4"
    # The chart's sessions stay on the screen; the summary comes along.
    assert details["history"]["points"] == []
    assert Decimal(details["history"]["summary"]["quantity"]) == Decimal(payload["quantity"])
    for name in ("allocation", "liquidity", "income_tax", "portfolio_evolution", "closed_positions"):
        assert not call(server, name).is_error, name


def test_someone_elses_investment_is_not_found(client, app, post_headers):
    trade, _, _ = setup_investment(client, post_headers)
    client.post("/api/auth/logout", headers=post_headers)
    register(client, email="bia@example.com", name="Bia Souza")
    server = build_server(app.state.database, user_id(app, "bia@example.com"))

    assert answer(call(server, "positions"))["result"] == []
    refused = call(server, "investment_details", {"instrument_id": trade["instrument_id"]})
    assert refused.is_error
    assert "Investimento não encontrado." in refused.content[0].text


def test_refuses_a_period_backwards_and_a_future_year(client, app):
    register(client)
    server = build_server(app.state.database, user_id(app, "ana@example.com"))
    backwards = call(server, "movements", {"start": "2026-02-01", "end": "2026-01-01"})
    assert backwards.is_error and "A data inicial é depois da final." in backwards.content[0].text
    future = call(server, "income_tax", {"year": date.today().year + 1})
    assert future.is_error and "O ano não pode estar no futuro." in future.content[0].text
    unknown = call(server, "benchmark_changes", {"start": "2026-01-01", "codes": ["selic"]})
    assert unknown.is_error and "Índice desconhecido: selic." in unknown.content[0].text


def test_the_investor_is_the_only_account_or_the_one_named(client, app):
    with pytest.raises(InvestorNotFound, match="ainda não tem conta"):
        investor_id(app.state.database, None)
    register(client)
    ana = investor_id(app.state.database, None)
    client.post("/api/auth/logout", headers={"Origin": "http://testserver", "Content-Type": "application/json"})
    register(client, email="bia@example.com", name="Bia Souza")
    with pytest.raises(InvestorNotFound, match="mais de uma conta"):
        investor_id(app.state.database, None)
    assert investor_id(app.state.database, " ANA@example.com ") == ana
    with pytest.raises(InvestorNotFound, match="Nenhuma conta"):
        investor_id(app.state.database, "caio@example.com")


def point(day: str, quota: str) -> PortfolioEvolutionPoint:
    zero = Decimal("0")
    return PortfolioEvolutionPoint(
        day=date.fromisoformat(day),
        invested=Decimal("100"),
        applied=Decimal("100"),
        market_value=Decimal("100") * Decimal(quota),
        purchases=zero,
        sales=zero,
        distributions=zero,
        result=Decimal("100") * Decimal(quota) - 100,
        quota=Decimal(quota),
    )


def test_the_evolution_keeps_the_base_and_the_end_of_each_month():
    report = PortfolioEvolutionResponse(
        portfolio_id=None,
        through=date(2026, 3, 10),
        since=date(2026, 1, 2),
        points=[
            point("2025-12-31", "1"),
            point("2026-01-02", "1.01"),
            point("2026-01-30", "1.02"),
            point("2026-02-27", "1.05"),
            point("2026-03-09", "1.08"),
            point("2026-03-10", "1.1"),
        ],
        limitations=[],
    )
    condensed = condense_evolution(report)
    assert [item.day.isoformat() for item in condensed.points] == [
        "2025-12-31",
        "2026-01-30",
        "2026-02-27",
        "2026-03-10",
    ]
    assert condensed.return_percentage == Decimal("10.00")
