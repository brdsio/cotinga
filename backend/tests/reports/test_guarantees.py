from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session

from app.models import BenchmarkQuote, Instrument
from tests.bank_securities.test_bank_securities import application, flat_cdi, headers, issuers  # noqa: F401
from tests.conftest import register


def apply(client, send, portfolio, account, n, *, day="2025-10-01", amount, **terms):
    body = application(
        portfolio,
        account,
        movement_date=day,
        amount=amount,
        terms=application(portfolio, account)["terms"]
        | {"indexer": "prefixado", "rate": "11", "maturity": "2030-01-02", "daily_liquidity": False}
        | terms,
        submission_id=f"{n:08d}-1111-4111-8111-111111111111",
    )
    response = client.post("/api/bank-securities/movements", headers=send, json=body)
    assert response.status_code == 201, response.text
    return response.json()["instrument_id"]


def test_guarantees_by_conglomerate_cooperative_and_liquidation(client, app, post_headers, issuers):  # noqa: F811
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    with Session(app.state.database.engine) as db:
        for day, rate in flat_cdi(date(2025, 9, 1), date.today() - timedelta(days=1)).items():
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=rate, source="test"))
        db.commit()

    # XP: a CDB and an LCA, one conglomerate over the limit.
    cdb = apply(client, send, portfolio, account, 1, amount="200000.00")
    apply(client, send, portfolio, account, 2, amount="100000.00", product="LCA")
    # A cooperative: FGCoop, on its own.
    coop = apply(client, send, portfolio, account, 3, amount="10000.00", product="RDB", issuer_cnpj="41180092")
    # Master and Master Múltiplo shared a conglomerate until the decree; liquidated,
    # they left it, but the FGC pays them as one.
    master = apply(client, send, portfolio, account, 4, amount="150000.00", issuer_cnpj="33923798")
    multiple = apply(client, send, portfolio, account, 5, amount="150000.00", issuer_cnpj="33884941")
    with Session(app.state.database.engine) as db:
        for instrument_id in (master, multiple):
            instrument = db.get(Instrument, instrument_id)
            data = json.loads(instrument.metadata_json)
            instrument.metadata_json = json.dumps(data | {"liquidated_on": "2025-11-18"})
            db.add(instrument)
        db.commit()

    report = client.get("/api/guarantees").json()
    assert report["portfolio_id"] == portfolio
    groups = {group["key"]: group for group in report["insured"]}
    assert set(groups) == {"C0052120", "C0050201", "41180092"}

    xp = groups["C0052120"]
    assert (xp["guarantor"], xp["name"], len(xp["titles"])) == ("FGC", "XP", 2)
    assert Decimal(xp["value"]) > 300000 and Decimal(xp["covered"]) == 250000
    assert Decimal(xp["above"]) == Decimal(xp["value"]) - 250000
    assert xp["titles"][0]["instrument_id"] == cdb and xp["titles"][0]["product"] == "deposit"

    sicredi = groups["41180092"]
    assert sicredi["guarantor"] == "FGCoop" and Decimal(sicredi["above"]) == 0
    assert sicredi["titles"][0]["instrument_id"] == coop

    liquidated = groups["C0050201"]
    assert liquidated["liquidated_on"] == "2025-11-18" and len(liquidated["titles"]) == 2
    assert Decimal(liquidated["covered"]) == 250000

    assert Decimal(report["covered"]) == 250000 * 2 + Decimal(sicredi["value"])
    assert Decimal(report["fgc_covered"]) == 500000
    assert Decimal(report["above"]) == Decimal(xp["above"]) + Decimal(liquidated["above"])
    assert Decimal(report["unsecured"]) == 0 and report["unsecured_groups"] == []
    assert (Decimal(report["limit"]), Decimal(report["ceiling"])) == (250000, 1000000)

    # The menu offers the page once there is private fixed income.
    assert client.get("/api/movements/exists", params={"credit": True}).json() == {"exists": True}
    other = client.post("/api/portfolios", headers=send, json={"name": "Outro CPF"}).json()["id"]
    empty = client.get("/api/guarantees", params={"portfolio_id": other}).json()
    assert empty["insured"] == [] and Decimal(empty["covered"]) == 0
    assert client.get("/api/guarantees", params={"portfolio_id": 9999}).status_code == 404


def test_no_credit_no_menu(client):
    register(client)
    assert client.get("/api/movements/exists", params={"credit": True}).json() == {"exists": False}


def test_debentures_and_certificates_have_no_guarantee(client, app, post_headers, monkeypatch):
    from app.sources.corporate_data import CurvePrice, parse_registry, parse_securitized
    from tests.corporate_debt.test_corporate_debt import cvm_zip, registry_bytes, sessions

    data = app.state.runtime.corporate_data
    data.store("snd_registry", parse_registry(registry_bytes()))
    data.store("cvm_cra_2026", parse_securitized(cvm_zip(), "CRA"))
    curve = [
        CurvePrice(day, Decimal(1000), Decimal(n), None, Decimal(1000 + n))
        for n, day in enumerate(sessions(date(2026, 1, 2), date.today()))
    ]
    monkeypatch.setattr(data, "curve_prices", lambda code, start, end: [p for p in curve if start <= p.day <= end])
    monkeypatch.setattr(data, "events", lambda code, end: [])
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    with Session(app.state.database.engine) as db:
        for day in sessions(date(2025, 12, 1), date.today() - timedelta(days=1)):
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=Decimal("0.040168"), source="test"))
        db.commit()
    for n, (kind, code, day, price, quantity) in enumerate(
        (
            ("debenture", "IPIPA6", "2026-01-05", "1001", "10"),
            ("securitized", "CRA019003V2", "2025-12-15", "1060", "5"),
        )
    ):
        bought = client.post(
            "/api/corporate-debt/movements",
            headers=send,
            json={
                "portfolio_id": portfolio,
                "investment_account_id": account,
                "kind": kind,
                "code": code,
                "movement_type": "purchase",
                "movement_date": day,
                "unit_price": price,
                "quantity": quantity,
                "submission_id": f"{n:08d}-2222-4222-8222-222222222222",
            },
        )
        assert bought.status_code == 201, bought.text

    report = client.get("/api/guarantees").json()
    assert report["insured"] == [] and Decimal(report["covered"]) == 0
    found = {group["key"]: group for group in report["unsecured_groups"]}
    # By the CNPJ root: the debenture's company, the CRA's securitization company.
    assert set(found) == {"33337122", "02773542"}
    assert found["33337122"]["guarantor"] is None and found["33337122"]["titles"][0]["asset_class"] == "corporate_bond"
    assert found["02773542"]["titles"][0]["product"] == "CRA"
    assert Decimal(report["unsecured"]) == sum(Decimal(group["value"]) for group in found.values())
