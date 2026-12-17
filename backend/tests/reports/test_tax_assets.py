from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pyarrow as pa

from app.funds.sync import synchronize_fund
from app.government_bonds.sync import synchronize_bond
from app.reports.tax_assets import listed_code
from app.sources.tesouro_direto import PRICE_SCHEMA
from tests.bank_securities.test_bank_securities import issuers  # noqa: F401
from tests.conftest import register
from tests.funds.test_funds import EQUITY, FUND, PENSION, funds, payload  # noqa: F401
from tests.funds.test_funds import headers as fund_headers
from tests.government_bonds.test_government_bonds import EDUCA, sessions
from tests.reports.test_guarantees import apply


def test_listed_assets_go_by_their_type():
    assert listed_code("STOCK") == ("03.01", "Ações")
    assert listed_code("BDR") == listed_code("BDR_ETF") == ("04.04", "Ativos negociados em bolsa")
    assert listed_code("ETF")[0] == "07.06"
    assert listed_code("FII")[0] == "07.03"
    assert listed_code("FIAGRO")[0] == "07.02"
    assert listed_code("FI_INFRA")[0] == "07.10"
    assert listed_code("FIP_IE")[0] == "07.07"


def test_every_asset_class_with_its_code_and_cost(client, app, post_headers, funds, issuers):  # noqa: F811
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)
    created = []
    for n, extra in enumerate(
        (
            {},
            {"fund_key": EQUITY},
            {"fund_key": PENSION, "product": "pension", "pension_plan": "VGBL", "tax_regime": "regressive"},
            {
                "fund_key": PENSION,
                "product": "pension",
                "pension_plan": "PGBL",
                "tax_regime": "regressive",
                "amount": "300.00",
            },
        ),
        start=1,
    ):
        body = payload(portfolio, account, submission_id=f"{n:08d}-2222-4222-8222-222222222222", **extra)
        response = client.post("/api/funds/movements", headers=send, json=body)
        assert response.status_code == 201, response.text
        created.append(response.json()["instrument_id"])
    for instrument_id in set(created):
        assert synchronize_fund(app.state.database, instrument_id, funds.data, download=False)
    cdb = apply(client, send, portfolio, account, 7, amount="5000.00")
    lca = apply(client, send, portfolio, account, 8, amount="8000.00", product="LCA")

    report = client.get("/api/taxes", params={"year": 2025, "portfolio_id": portfolio}).json()
    assert report["listed"] is False
    assert report["years"][0] == 2024
    rows = {(row["instrument_id"], row["code"]): row for row in report["holdings"]}
    fixed, equity, pension = created[0], created[1], created[2]

    fund = rows[(fixed, "07.01")]
    assert (fund["category"], fund["asset_class"], fund["product"]) == ("fund", "fund", "fund")
    assert Decimal(fund["previous_cost"]) == Decimal(fund["cost"]) == 1000
    assert Decimal(fund["quantity"]) > 0
    assert Decimal(rows[(equity, "07.04")]["cost"]) == 1000

    # A VGBL by the premiums paid; a PGBL is not a bem, only named.
    vgbl = rows[(pension, "99.06")]
    assert Decimal(vgbl["previous_cost"]) == Decimal(vgbl["cost"]) == 1000
    assert len([row for row in report["holdings"] if row["instrument_id"] == pension]) == 1
    assert len(report["pgbl_plans"]) == 1

    # Bank titles: taxed or exempt, applied in 2025, without units.
    taxed = rows[(cdb, "04.02")]
    assert (taxed["product"], taxed["quantity"], taxed["previous_quantity"]) == ("deposit", None, None)
    assert (Decimal(taxed["previous_cost"]), Decimal(taxed["cost"])) == (0, 5000)
    assert Decimal(rows[(lca, "04.03")]["cost"]) == 8000

    # In the order of the return's codes.
    codes = [row["code"] for row in report["holdings"]]
    assert codes == sorted(codes)

    # The year before: only what was held on 31/12/2023 and 31/12/2024.
    earlier = client.get("/api/taxes", params={"year": 2024, "portfolio_id": portfolio}).json()
    assert {row["instrument_id"] for row in earlier["holdings"]} == {fixed, equity, pension}
    assert all(Decimal(row["previous_cost"]) == 0 for row in earlier["holdings"])


def test_tesouro_direto_by_the_cost_of_the_bonds_held(client, app, post_headers):
    today = date.today()
    days = sessions(today - timedelta(days=150), today - timedelta(days=1))
    data = app.state.runtime.tesouro_data
    data.store(
        "prices",
        pa.Table.from_pylist(
            [
                {
                    "bond_type": EDUCA,
                    "maturity": date(2034, 12, 15),
                    "day": day,
                    "buy_rate": "7",
                    "sell_rate": "7.1",
                    "buy_price": "3010",
                    "sell_price": "3000",
                    "base_price": "3000",
                }
                for day in days
            ],
            schema=PRICE_SCHEMA,
        ),
    )
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)
    created = client.post(
        "/api/government-bonds/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "code": "EDUCA-20341215",
            "movement_type": "purchase",
            "movement_date": days[10].isoformat(),
            "unit_price": "3010.00",
            "quantity": "2",
            "submission_id": "00000001-3333-4333-8333-333333333333",
        },
    )
    assert created.status_code == 201, created.text
    assert synchronize_bond(app.state.database, created.json()["instrument_id"], data, download=False)

    report = client.get("/api/taxes", params={"year": today.year, "portfolio_id": portfolio}).json()
    (row,) = report["holdings"]
    assert (row["code"], row["category"], row["asset_class"]) == ("04.02", "government_bond", "government_bond")
    # In the year still running, the position today.
    assert (Decimal(row["quantity"]), Decimal(row["cost"])) == (2, Decimal("6020.00"))
    held_before = days[10].year < today.year
    assert Decimal(row["previous_cost"]) == (Decimal("6020.00") if held_before else 0)


def test_income_of_the_year_exempt_or_taxed_by_the_net(client, app, post_headers, funds, issuers):  # noqa: F811
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)
    fund = client.post("/api/funds/movements", headers=send, json=payload(portfolio, account)).json()["instrument_id"]
    assert synchronize_fund(app.state.database, fund, funds.data, download=False)
    redeemed = client.post(
        "/api/funds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            movement_type="redemption",
            movement_date="2025-01-10",
            quota=funds.growth[date(2025, 1, 10)],
            amount=None,
            redeem_all=True,
            tax_regime=None,
            withholding_tax="12.34",
            submission_id="55555555-5555-4555-8555-555555555555",
        ),
    )
    assert redeemed.status_code == 201, redeemed.text
    cdb = apply(client, send, portfolio, account, 7, amount="5000.00")
    lca = apply(client, send, portfolio, account, 8, amount="8000.00", product="LCA")
    for n, (title, kind, amount, tax) in enumerate(
        ((cdb, "full_redemption", "5050.00", "10.00"), (lca, "redemption", "1000.00", "0")), start=1
    ):
        response = client.post(
            "/api/bank-securities/movements",
            headers=send,
            json={
                "portfolio_id": portfolio,
                "investment_account_id": account,
                "instrument_id": title,
                "movement_type": kind,
                "movement_date": "2025-11-03",
                "amount": amount,
                "withholding_tax": tax,
                "submission_id": f"{n:08d}-4444-4444-8444-444444444444",
            },
        )
        assert response.status_code == 201, response.text

    report = client.get("/api/taxes", params={"year": 2025, "portfolio_id": portfolio}).json()
    incomes = {row["instrument_id"]: row for row in report["incomes"]}

    # The CDB: what came in less what was applied; by the net, code 06.
    taxed = incomes[cdb]
    assert taxed["kind"] == "fixed_income"
    assert (Decimal(taxed["gross"]), Decimal(taxed["withholding"]), Decimal(taxed["net"])) == (50, 10, 40)
    # The LCA: exempt (code 12), nothing withheld.
    exempt = incomes[lca]
    assert exempt["kind"] == "exempt_fixed_income"
    assert Decimal(exempt["gross"]) > 0 and Decimal(exempt["withholding"]) == 0
    assert exempt["net"] == exempt["gross"]
    # The fund: the gain before come-cotas, and every tax it made final.
    income = incomes[fund]
    assert income["kind"] == "fixed_income"
    assert Decimal(income["withholding"]) > Decimal("12.34")
    assert Decimal(income["net"]) == Decimal(income["gross"]) - Decimal(income["withholding"])
    # Fully redeemed: still a bem on 31/12/2024, none on 31/12/2025.
    (held,) = [row for row in report["holdings"] if row["instrument_id"] == fund]
    assert (Decimal(held["previous_cost"]), Decimal(held["cost"])) == (1000, 0)
    # The year before had no income.
    assert not client.get("/api/taxes", params={"year": 2024, "portfolio_id": portfolio}).json()["incomes"]


def test_pension_contributions_and_redemptions_by_plan_and_table(client, app, post_headers, funds):  # noqa: F811
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)
    pension = {"product": "pension", "fund_key": PENSION}
    created = None
    for n, (plan, table, day, amount) in enumerate(
        (
            ("PGBL", "regressive", "2024-01-02", "1000.00"),
            ("PGBL", "progressive", "2025-01-02", "500.00"),
            ("VGBL", "regressive", "2024-01-02", "1000.00"),
        ),
        start=1,
    ):
        body = payload(
            portfolio,
            account,
            **pension,
            pension_plan=plan,
            tax_regime=table,
            movement_date=day,
            quota=funds.growth[date.fromisoformat(day)],
            amount=amount,
            submission_id=f"{n:08d}-5555-4555-8555-555555555555",
        )
        response = client.post("/api/funds/movements", headers=send, json=body)
        assert response.status_code == 201, response.text
        created = response.json()["instrument_id"]
    assert synchronize_fund(app.state.database, created, funds.data, download=False)
    for n, (plan, table, tax) in enumerate(
        (("PGBL", "regressive", "100.00"), ("PGBL", "progressive", "75.00"), ("VGBL", "regressive", "10.00")),
        start=4,
    ):
        body = payload(
            portfolio,
            account,
            **pension,
            pension_plan=plan,
            tax_regime=table,
            movement_type="redemption",
            movement_date="2025-01-10",
            quota=funds.growth[date(2025, 1, 10)],
            amount=None,
            redeem_all=True,
            withholding_tax=tax,
            submission_id=f"{n:08d}-5555-4555-8555-555555555555",
        )
        response = client.post("/api/funds/movements", headers=send, json=body)
        assert response.status_code == 201, response.text

    report = client.get("/api/taxes", params={"year": 2025, "portfolio_id": portfolio}).json()
    # The PGBL contributions of the year: Pagamentos Efetuados, code 36.
    (contribution,) = report["pension_contributions"]
    assert (contribution["instrument_id"], Decimal(contribution["amount"])) == (created, 500)
    incomes = {(row["ticker"].rsplit(" · ", 1)[1], row["kind"]): row for row in report["incomes"]}
    assert set(incomes) == {("PGBL", "pension_exclusive"), ("PGBL", "pension_taxable"), ("VGBL", "pension_exclusive")}
    # A PGBL is taxed on the whole amount, by its table.
    regressive = incomes[("PGBL", "pension_exclusive")]
    assert Decimal(regressive["gross"]) > 1000 and Decimal(regressive["withholding"]) == 100
    progressive = incomes[("PGBL", "pension_taxable")]
    assert Decimal(progressive["gross"]) > 500 and Decimal(progressive["withholding"]) == 75
    # A VGBL only on the gain.
    vgbl = incomes[("VGBL", "pension_exclusive")]
    assert 0 < Decimal(vgbl["gross"]) < 1000 and Decimal(vgbl["withholding"]) == 10
    assert Decimal(vgbl["net"]) == Decimal(vgbl["gross"]) - 10
    # 2024: the regressive PGBL's contribution.
    earlier = client.get("/api/taxes", params={"year": 2024, "portfolio_id": portfolio}).json()
    assert [Decimal(row["amount"]) for row in earlier["pension_contributions"]] == [1000]


def test_every_investment_says_its_class_and_api_segment(client, app, post_headers, funds, issuers):  # noqa: F811
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)
    fund = client.post("/api/funds/movements", headers=send, json=payload(portfolio, account)).json()["instrument_id"]
    lca = apply(client, send, portfolio, account, 8, amount="8000.00", product="LCA")
    found = {instrument: client.get(f"/api/investments/{instrument}").json() for instrument in (fund, lca)}
    assert (found[fund]["asset_class"], found[fund]["segment"]) == ("fund", "funds")
    assert (found[lca]["asset_class"], found[lca]["segment"]) == ("private_credit", "bank-securities")
    # Someone else's investment, or one never recorded: not found.
    assert client.get("/api/investments/999999").status_code == 404
