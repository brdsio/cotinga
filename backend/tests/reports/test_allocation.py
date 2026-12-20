from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session

from app.funds.sync import synchronize_fund
from app.models import BenchmarkQuote, DailyPrice
from app.reports.allocation import fund_class
from tests.bank_securities.test_bank_securities import flat_cdi, issuers  # noqa: F401
from tests.conftest import register
from tests.funds.test_funds import EQUITY, FUND, PENSION, funds, payload  # noqa: F401
from tests.funds.test_funds import headers as fund_headers
from tests.reports.test_guarantees import apply


def test_funds_go_by_their_strategy():
    assert fund_class("Ações", None, "GAMA FIF") == ("equity_funds", False)
    assert fund_class(None, "Previdência Ações Ativo", "X PREV") == ("equity_funds", False)
    assert fund_class("Multimercado", "Multimercados Livre", "X") == ("multimarket", False)
    assert fund_class(None, "Previdência Balanceados de 15-30", "X") == ("multimarket", False)
    assert fund_class("Cambial", None, "X DOLAR") == ("currency", False)
    # Renda fixa by the indexer ANBIMA or the name tells.
    assert fund_class("Renda Fixa", None, "X IMA-B 5 FIC RF") == ("inflation", False)
    assert fund_class("Renda Fixa", None, "X IRF-M FIF RF") == ("pre", False)
    # "Indexados" follow any index: the name first, else IMA-B, presumed.
    assert fund_class("Renda Fixa", "Renda Fixa Indexados", "X") == ("inflation", True)
    assert fund_class("Renda Fixa", "Renda Fixa Indexados", "X PRÉ IRF-M1+ FIC") == ("pre", False)
    assert fund_class("Renda Fixa", "Renda Fixa Indexados", "X IDKA PRÉ 2 FIF") == ("pre", False)
    assert fund_class("Renda Fixa", "Renda Fixa Indexados", "X IMA-S LP FIF") == ("post", False)
    assert fund_class("Renda Fixa", None, "X JURO REAL FIC RF") == ("inflation", False)
    assert fund_class("Renda Fixa", None, "X ÍNDICE DE PREÇOS FIC RF") == ("inflation", False)
    assert fund_class("Renda Fixa", None, "X PÓS-FIXADO FIC RF") == ("post", False)
    # The bond or index in the name, as for the ETFs.
    assert fund_class("Renda Fixa", "Previdência RF Duração Livre Crédito Livre", "X NTN-B 2045 PREV FIF RF") == (
        "inflation",
        False,
    )
    assert fund_class("Renda Fixa", None, "X IDKA IPCA 2A FIF RF") == ("inflation", False)
    assert fund_class("Renda Fixa", None, "X LTN 2028 FIF RF") == ("pre", False)
    assert fund_class("Renda Fixa", None, "X REFERENCIADO DI FIF") == ("post", False)
    assert fund_class("Renda Fixa", None, "X TESOURO SELIC FIF RF") == ("post", False)
    # Nothing said: post-fixed, presumed.
    assert fund_class("Renda Fixa", "Renda Fixa Duração Livre Crédito Livre", "X") == ("post", True)
    assert fund_class(None, None, "X FIC") == ("post", True)
    # Without a class, the name.
    assert fund_class(None, None, "GUEPARDO C FIC FIA") == ("equity_funds", False)
    # A class wins over the name.
    assert fund_class("Multimercado", None, "ACOES E JUROS FIF") == ("multimarket", False)


def test_groups_classes_and_items(client, app, post_headers, funds, issuers):  # noqa: F811
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)
    created = [
        client.post("/api/funds/movements", headers=send, json=payload(portfolio, account, fund_key=key, **extra))
        for key, extra in (
            (FUND, {}),
            (EQUITY, {"submission_id": "22222222-2222-4222-8222-222222222222"}),
        )
    ]
    fixed, equity = (response.json() for response in created)
    for movement in (fixed, equity):
        assert synchronize_fund(app.state.database, movement["instrument_id"], funds.data, download=False)
    stock = client.post(
        "/api/listed/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "ticker": "petr4",
            "trade_date": "2024-01-02",
            "quantity": "10",
            "unit_price": "30.00",
            "fees": "0",
            "submission_id": "66666666-6666-4666-8666-666666666666",
        },
    ).json()
    with Session(app.state.database.engine) as db:
        db.add(
            DailyPrice(
                instrument_id=stock["instrument_id"],
                trading_date=date(2024, 1, 2),
                close=Decimal("31"),
                currency="BRL",
                source="test",
            )
        )
        for day, rate in flat_cdi(date(2025, 9, 1), date.today() - timedelta(days=1)).items():
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=rate, source="test"))
        db.commit()
    pre = apply(client, send, portfolio, account, 7, amount="5000.00")
    post = apply(client, send, portfolio, account, 8, amount="8000.00", indexer="cdi", rate="100", product="LCA")
    inflation = apply(client, send, portfolio, account, 9, amount="3000.00", indexer="ipca", rate="6")

    report = client.get("/api/allocation").json()
    assert report["portfolio_id"] is None and report["as_of"] == date.today().isoformat()
    items = {item["instrument_id"]: item for item in report["items"]}
    found = {key: (item["group"], item["allocation_class"]) for key, item in items.items()}
    assert found[fixed["instrument_id"]] == ("fixed_income", "post")
    assert items[fixed["instrument_id"]]["presumed"] is True
    assert items[fixed["instrument_id"]]["detail"] == "Fundo · Renda Fixa"
    assert found[equity["instrument_id"]] == ("equity", "equity_funds")
    assert found[pre] == ("fixed_income", "pre")
    assert found[post] == ("fixed_income", "post")
    assert (items[post]["detail"], items[post]["presumed"]) == ("LCA", False)
    assert found[inflation] == ("fixed_income", "inflation")
    assert Decimal(items[stock["instrument_id"]]["value"]) == 310

    # Every group and class, in order, the empty ones too; the sums add up.
    assert [group["key"] for group in report["groups"]] == ["equity", "fixed_income", "alternative"]
    classes = {group["key"]: [entry["key"] for entry in group["classes"]] for group in report["groups"]}
    assert classes == {
        "equity": ["stocks", "fii", "etf", "bdr", "equity_funds", "other_listed"],
        "fixed_income": ["post", "pre", "inflation"],
        "alternative": ["multimarket", "currency"],
    }
    total = Decimal(report["total"])
    assert sum(Decimal(group["value"]) for group in report["groups"]) == total
    assert total == sum(Decimal(item["value"]) for item in report["items"])
    for group in report["groups"]:
        assert sum(Decimal(entry["value"]) for entry in group["classes"]) == Decimal(group["value"])
    # The largest first.
    values = [Decimal(item["value"]) for item in report["items"]]
    assert values == sorted(values, reverse=True)

    assert client.get("/api/allocation", params={"portfolio_id": 9999}).status_code == 404


def test_pension_multimarket_is_alternative(client, app, post_headers, funds):  # noqa: F811
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)
    body = payload(
        portfolio, account, product="pension", fund_key=PENSION, pension_plan="VGBL", tax_regime="regressive"
    )
    response = client.post("/api/funds/movements", headers=send, json=body)
    assert response.status_code == 201, response.text
    assert synchronize_fund(app.state.database, response.json()["instrument_id"], funds.data, download=False)
    (item,) = client.get("/api/allocation").json()["items"]
    assert (item["group"], item["allocation_class"]) == ("alternative", "multimarket")
    assert item["detail"].startswith("Previdência")

    url = f"/api/allocation/{item['instrument_id']}"
    change = {"allocation_class": "inflation", "version": item["version"]}
    assert client.put(url, headers=send, json=change).status_code == 204
    assert client.put(url, headers=send, json=change).status_code == 409
    report = client.get(f"/api/allocation?portfolio_id={portfolio}").json()
    (changed,) = report["items"]
    assert changed["manual"] and changed["automatic_class"] == "multimarket"
    assert changed["group"] == "fixed_income" and changed["allocation_class"] == "inflation"
    assert changed["value"] == item["value"] == report["total"]
    reset = {"allocation_class": None, "version": changed["version"]}
    assert client.put(url, headers=send, json=reset).status_code == 204
    (restored,) = client.get("/api/allocation").json()["items"]
    assert not restored["manual"] and restored["allocation_class"] == "multimarket"


def test_cdb_maturities_and_group_edit(client, app, post_headers, issuers):  # noqa: F811
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)

    def invest(n, **terms):
        return apply(client, send, portfolio, account, n, amount="1000.00", **terms)

    invest(1)
    (single,) = client.get("/api/allocation").json()["items"]
    assert single["name"].endswith(" · 01/2030") and "%" not in single["name"]
    assert single["additional_versions"] is None
    invest(2, rate="12")
    (same,) = client.get("/api/allocation").json()["items"]
    assert not same["multiple_maturities"] and "02/01/2030" in same["name"]
    invest(3, maturity="2030-01-15")
    report = client.get("/api/allocation").json()
    (row,) = report["items"]
    assert single["detail"] == same["detail"] == row["detail"] == "CDB"
    assert row["multiple_maturities"] and row["value"] == report["total"]
    assert row["name"].endswith(" · Múltiplos Vencimentos")
    assert "Prefixado" not in row["name"] and "títulos" not in row["name"]
    assert len(row["additional_versions"]) == 2
    url = f"/api/allocation/{row['instrument_id']}"
    body = {"allocation_class": "post", "version": row["version"], "additional_versions": row["additional_versions"]}
    assert client.put(url, headers=send, json=body).status_code == 204
    (changed,) = client.get("/api/allocation").json()["items"]
    assert changed["allocation_class"] == "post" and changed["value"] == row["value"]

    # A stale sibling must leave even the first title unchanged.
    reset = {"allocation_class": None, "version": changed["version"], "additional_versions": row["additional_versions"]}
    assert client.put(url, headers=send, json=reset).status_code == 409
    assert client.get("/api/allocation").json()["items"] == [changed]
    reset["additional_versions"] = changed["additional_versions"]
    assert client.put(url, headers=send, json=reset).status_code == 204
    (restored,) = client.get("/api/allocation").json()["items"]
    assert restored["allocation_class"] == "pre" and not restored["manual"]


def test_cdb_indexers_stay_separate_in_post(client, app, post_headers, issuers):  # noqa: F811
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)
    with Session(app.state.database.engine) as db:
        for day, rate in flat_cdi(date(2025, 9, 1), date.today() - timedelta(days=1)).items():
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=rate, source="test"))
        db.commit()
    for n, (indexer, rate) in enumerate([("cdi", "100"), ("cdi", "102"), ("cdi_spread", "1"), ("cdi_spread", "2")], 1):
        apply(client, send, portfolio, account, n, amount="1000.00", indexer=indexer, rate=rate)
    rows = client.get("/api/allocation").json()["items"]
    assert len(rows) == 2
    assert {row["allocation_class"] for row in rows} == {"post"}
    assert all(len(row["additional_versions"]) == 1 for row in rows)
    assert all("CDI" not in row["name"] for row in rows)
