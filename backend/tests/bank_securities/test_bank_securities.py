from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlmodel import Session, select

from app.bank_securities.details import bank_details
from app.bank_securities.ledger import (
    BankLedgerError,
    BankTerms,
    Curve,
    available,
    figures,
    redemption_estimate,
    replay,
    short_issuer,
)
from app.core.time_weighted import Step, chained_return
from app.investments.evolution import portfolio_evolution
from app.market.calendar import NATIONAL
from app.models import BenchmarkQuote, Movement, User
from app.security import CSRF_COOKIE_NAME
from app.sources.bank_issuers import BankIssuers, parse_rows, quarter_of, quarters
from tests.conftest import register

# 0,040168% a day: about 10,65% a year.
CDI_DAY = Decimal("0.040168")


def business_days(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if NATIONAL.is_session(day):
            days.append(day)
        day += timedelta(days=1)
    return days


def flat_cdi(start: date, end: date, rate: Decimal = CDI_DAY) -> dict[date, Decimal]:
    return {day: rate for day in business_days(start, end)}


def terms(
    indexer: str = "cdi",
    rate: str = "100",
    *,
    product: str = "CDB",
    maturity: date = date(2027, 1, 4),
    daily: bool = True,
) -> BankTerms:
    return BankTerms(
        product=product,
        issuer="33264668",
        issuer_name="BANCO XP S.A.",
        indexer=indexer,
        rate=Decimal(rate),
        maturity=maturity,
        daily_liquidity=daily,
    )


def movement(
    day: date,
    amount: str,
    kind: str = "bank_buy",
    *,
    id: int,
    portfolio: int = 1,
    account: int = 1,
    tax: str = "0",
    iof: str = "0",
) -> Movement:
    return Movement(
        id=id,
        user_id=1,
        instrument_id=1,
        portfolio_id=portfolio,
        investment_account_id=account,
        submission_id=str(id),
        movement_date=day,
        movement_type=kind,
        quantity=Decimal(amount),
        unit_price=Decimal("1"),
        withholding_tax=Decimal(tax),
        iof=Decimal(iof),
    )


# The curve -------------------------------------------------------------------


def test_cdi_accrues_each_business_day_to_the_next():
    cdi = flat_cdi(date(2024, 1, 1), date(2024, 12, 31))
    index = Curve(cdi).index(terms(), date(2024, 1, 2), date(2024, 1, 8))
    # Friday's rate accrues once, on Monday; the weekend adds nothing.
    daily = 1 + CDI_DAY / 100
    assert index[date(2024, 1, 2)] == 1
    assert index[date(2024, 1, 5)] == (daily**3).quantize(Decimal("1e-16"))
    assert index[date(2024, 1, 6)] == index[date(2024, 1, 7)] == index[date(2024, 1, 5)] * 1
    assert index[date(2024, 1, 8)] == (daily**4).quantize(Decimal("1e-16"))
    # 110% of the CDI, and CDI + 1% a year.
    pct = Curve(cdi).index(terms("cdi", "110"), date(2024, 1, 2), date(2024, 1, 3))
    assert pct[date(2024, 1, 3)] == (1 + CDI_DAY / 100 * Decimal("1.1")).quantize(Decimal("1e-16"))
    spread = Curve(cdi).index(terms("cdi_spread", "1"), date(2024, 1, 2), date(2024, 1, 3))
    assert spread[date(2024, 1, 3)] == (daily * Decimal("1.01") ** (Decimal(1) / 252)).quantize(Decimal("1e-16"))


def test_cdi_after_the_last_published_repeats_and_is_noted():
    rates = Curve(flat_cdi(date(2024, 1, 1), date(2024, 1, 10)))
    title = terms()
    index = rates.index(title, date(2024, 1, 2), date(2024, 1, 16))
    days = len(business_days(date(2024, 1, 2), date(2024, 1, 15)))
    assert index[date(2024, 1, 16)] == ((1 + CDI_DAY / 100) ** days).quantize(Decimal("1e-16"))
    (note,) = rates.missing(title, date(2024, 1, 2), date(2024, 1, 16))
    assert "10/01/2024" in note


def test_prefixado_over_252_business_days_is_the_rate():
    days = business_days(date(2024, 1, 2), date(2025, 6, 1))
    end = days[252]
    index = Curve().index(terms("prefixado", "12"), days[0], end)
    assert abs(index[end] - Decimal("1.12")) < Decimal("1e-14")


def test_ipca_follows_the_ntnb_steps_on_the_15th():
    ipca = {date(2024, 1, 1): Decimal("0.42"), date(2024, 2, 1): Decimal("0.83"), date(2024, 3, 1): Decimal("0.16")}
    rates = Curve(ipca=ipca)
    index = rates.index(terms("ipca", "0"), date(2024, 1, 15), date(2024, 5, 15))
    # On the 15th the month's IPCA is in full: January's from 15/01 to 15/02.
    assert index[date(2024, 2, 15)] == Decimal("1.0042")
    assert index[date(2024, 3, 15)] == (Decimal("1.0042") * Decimal("1.0083")).quantize(Decimal("1e-16"))
    # Between two 15ths, pro rata by calendar days (29 of February's 29).
    assert index[date(2024, 3, 1)] == (Decimal("1.0042") * Decimal("1.0083") ** (Decimal(15) / 29)).quantize(
        Decimal("1e-16")
    )
    # April's IPCA is not published: March's repeats.
    assert index[date(2024, 5, 15)] == (Decimal("1.0042") * Decimal("1.0083") * Decimal("1.0016") ** 2).quantize(
        Decimal("1e-16")
    )
    assert "03/2024" in rates.missing(terms("ipca", "6"), date(2024, 1, 15), date(2024, 5, 15))[0]
    # The real rate on top, by business days.
    real = rates.index(terms("ipca", "6"), date(2024, 1, 15), date(2024, 2, 15))
    du = len(business_days(date(2024, 1, 15), date(2024, 2, 14)))
    assert abs(real[date(2024, 2, 15)] - Decimal("1.0042") * Decimal("1.06") ** (Decimal(du) / 252)) < Decimal("1e-14")


def test_terms_name_and_code():
    title = terms("ipca", "6.5", maturity=date(2030, 5, 15), daily=False)
    assert title.name == "CDB XP IPCA + 6,5% a.a. 05/2030"
    assert title.code.startswith("CDB-33264668-") and len(title.code) <= 32
    assert title.code != terms("ipca", "6.5", maturity=date(2030, 5, 15), daily=True).code
    assert BankTerms.from_metadata(title.as_metadata()) == title
    assert short_issuer("BANCO MASTER DE INVESTIMENTO S.A.") == "Master"
    assert terms(product="LCA").kind == "security" and terms(product="LCA").exempt


# The ledger ------------------------------------------------------------------


def test_redemptions_take_the_oldest_lots_on_the_curve():
    rates = Curve(flat_cdi(date(2024, 1, 1), date(2024, 12, 31)))
    title = terms()
    first, second = movement(date(2024, 1, 2), "1000", id=1), movement(date(2024, 3, 1), "2000", id=2)
    state = replay([first, second], title, rates, date(2024, 6, 3))
    value = state.value(date(2024, 6, 3))
    assert value == available(state, 1, 1, date(2024, 6, 3))
    old = state.value_of(state.open_lots()[0], date(2024, 6, 3))
    second_value = state.value_of(state.open_lots()[1], date(2024, 6, 3))
    # More than the first lot: it closes and the rest comes from the second.
    redemption = movement(date(2024, 6, 3), format(old + 500, "f"), "bank_redeem", id=3)
    state = replay([first, second, redemption], title, rates, date(2024, 6, 3), exact={3})
    (lot,) = state.open_lots()
    assert lot.movement.id == 2 and abs(state.value(date(2024, 6, 3)) - (value - old - 500)) < Decimal("0.01")
    (done,) = state.redemptions
    # The first lot's cost and the second's in the proportion taken.
    assert abs(done.cost - (1000 + 2000 * (done.gross - old) / second_value)) < Decimal("1e-20")
    assert done.tax > 0 and done.iof == 0
    assert abs(state.realized - (done.gross - done.cost)) < Decimal("1e-20")
    too_much = movement(date(2024, 6, 3), format(value + 100, "f"), "bank_redeem", id=4)
    with pytest.raises(BankLedgerError, match="excede"):
        replay([first, second, too_much], title, rates, date(2024, 6, 3), exact={4})
    # A full redemption closes everything at what the bank paid.
    whole = movement(date(2024, 6, 3), "2900", "bank_redeem_all", id=5)
    state = replay([first, second, whole], title, rates, date(2024, 6, 3), exact={5})
    assert state.open_lots() == [] and state.realized == Decimal("2900") - Decimal("3000")


def test_maturity_redeems_at_the_curve_with_estimated_tax():
    rates = Curve(flat_cdi(date(2024, 1, 1), date(2025, 12, 31)))
    title = terms(maturity=date(2025, 1, 2), daily=False)
    state = replay(
        [movement(date(2024, 1, 2), "1000", id=1)],
        title,
        rates,
        date(2025, 3, 1),
        days=[date(2024, 12, 31), date(2025, 1, 3)],
    )
    (maturity,) = state.maturities
    assert state.matured_on == date(2025, 1, 2) and maturity.gross > 1100
    # 366 days: 17,5%.
    assert maturity.tax == (Decimal("0.175") * (maturity.gross - 1000))
    assert state.snapshots[date(2025, 1, 3)].value == 0 and state.snapshots[date(2024, 12, 31)].value > 1100
    after = movement(date(2025, 1, 10), "100", "bank_redeem", id=2)
    with pytest.raises(BankLedgerError, match="venceu"):
        replay([movement(date(2024, 1, 2), "1000", id=1), after], title, rates, date(2025, 3, 1), exact={2})


def secondary(**values) -> BankTerms:
    """A prefixado CDB bought in the secondary market at 14% a year (the purchase's rate)."""
    defaults = {
        "product": "CDB",
        "issuer": "33923798",
        "issuer_name": "BANCO MASTER S.A.",
        "indexer": "prefixado",
        "rate": Decimal("14"),
        "maturity": date(2027, 1, 4),
        "daily_liquidity": False,
        "by_unit": True,
    }
    return BankTerms(**(defaults | values))


def priced(day: date, quantity: str, price: str, kind: str = "bank_buy", *, id: int, tax: str = "0") -> Movement:
    item = movement(day, quantity, kind, id=id, tax=tax)
    item.unit_price = Decimal(price)
    return item


def test_a_title_by_unit_price_has_its_own_code():
    title = secondary()
    assert title.by_unit and not terms().by_unit
    assert BankTerms.from_metadata(title.as_metadata()) == title
    assert title.code != secondary(by_unit=False).code


def test_a_secondary_purchase_grows_from_the_pu_paid_by_the_purchase_rate():
    rates = Curve()
    title = secondary()
    bought = date(2024, 7, 1)
    buy = priced(bought, "10", "1087.53", id=1)
    state = replay([buy], title, rates, date(2025, 1, 2))
    (lot,) = state.open_lots()
    assert (lot.quantity, lot.cost) == (10, Decimal("10875.30"))
    # Worth what was paid on the day, then 14% a year over business days.
    growth = rates.index(title, bought, date(2025, 1, 2))[date(2025, 1, 2)]
    assert state.value(bought) == Decimal("10875.30")
    assert abs(state.value(date(2025, 1, 2)) - Decimal("10875.30") * growth) < Decimal("1e-20")
    assert state.quantity() == 10

    # A sale of four units at its own PU, below the curve: the proceeds, not the curve, over the cost.
    sold_on = date(2025, 1, 2)
    sale = priced(sold_on, "4", "1100", "bank_redeem", id=2)
    state = replay([buy, sale], title, rates, sold_on, exact={2})
    (done,) = state.redemptions
    assert done.gross == 4400 and done.cost == Decimal("4350.12")
    assert state.realized == Decimal("4400") - Decimal("4350.12")
    assert done.curve_value > done.gross
    # 185 days: 20% on the gain over the price paid.
    assert done.tax == Decimal("0.2") * (Decimal("4400") - Decimal("4350.12"))
    assert state.quantity() == 6 and state.cost == Decimal("6525.18")
    tax, _ = redemption_estimate(state, title, 1, 1, Decimal("6600"), sold_on, quantity=Decimal("6"))
    assert tax == Decimal("0.2") * (Decimal("6600") - Decimal("6525.18"))

    too_many = priced(sold_on, "11", "1000", "bank_redeem", id=3)
    with pytest.raises(BankLedgerError, match="excede os 10"):
        replay([buy, too_many], title, rates, sold_on, exact={3})

    # The FGC pays its own figure: a full redemption by the amount paid closes it.
    fgc = movement(sold_on, "6500", "bank_redeem_all", id=4)
    state = replay([buy, sale, fgc], title, rates, sold_on, exact={4})
    assert state.open_lots() == [] and state.realized == Decimal("4400") + 6500 - Decimal("10875.30")


def test_letters_are_exempt_and_iof_takes_the_first_month():
    rates = Curve(flat_cdi(date(2024, 1, 1), date(2024, 12, 31)))
    exempt = figures(terms(product="LCI"), date(2024, 1, 2), date(2024, 1, 12), Decimal("1010"), Decimal("1000"))
    assert (exempt.tax, exempt.iof, exempt.bracket) == (0, 0, "isento")
    taxed = figures(terms(), date(2024, 1, 2), date(2024, 1, 12), Decimal("1010"), Decimal("1000"))
    # 10 days: 66% of the gain to IOF, 22,5% of the rest to IR.
    assert taxed.iof == Decimal("6.6") and taxed.tax == Decimal("0.225") * (10 - Decimal("6.6"))
    state = replay([movement(date(2024, 1, 2), "1000", id=1)], terms(), rates, date(2024, 7, 1))
    tax, iof = redemption_estimate(state, terms(), 1, 1, Decimal("500"), date(2024, 7, 1))
    assert tax > 0 and iof == 0


# Issuers ---------------------------------------------------------------------


def registry_rows(master_group: str | None = "C0050201", status: str = "A") -> list[dict]:
    return [
        {
            "CodInst": "33923798",
            "NomeInstituicao": "BANCO MASTER S/A",
            "SegmentoTb": "Banco Comercial",
            "Tcb": "B1",
            "Sr": "S3",
            "CodConglomeradoFinanceiro": master_group,
            "CodConglomeradoPrudencial": "C0080367" if master_group else None,
            "CnpjInstituicaoLider": "33923798" if master_group else None,
            "Situacao": status,
            "Uf": "SP",
            "Municipio": "São Paulo",
            "DataInicioAtividade": 197512,
        },
        {
            "CodInst": "33884941",
            "NomeInstituicao": "BANCO MASTER MÚLTIPLO S.A.",
            "SegmentoTb": "Banco Múltiplo",
            "Tcb": "B1",
            "Sr": "S3",
            "CodConglomeradoFinanceiro": master_group,
            "CodConglomeradoPrudencial": "C0080367" if master_group else None,
            "CnpjInstituicaoLider": "33923798" if master_group else None,
            "Situacao": status,
        },
        {
            "CodInst": "33264668",
            "NomeInstituicao": "BANCO XP S.A.",
            "SegmentoTb": "Banco Múltiplo",
            "Tcb": "B1",
            "Sr": "S2",
            "CodConglomeradoFinanceiro": "C0052120",
            "CodConglomeradoPrudencial": "C0082475",
            "CnpjInstituicaoLider": "33264668",
            "Situacao": "A",
        },
        {
            "CodInst": "41180092",
            "NomeInstituicao": "COOPERATIVA DE CRÉDITO - SICREDI EXPANSÃO",
            "SegmentoTb": "Cooperativa de Crédito",
            "Tcb": "B3S",
            "Situacao": "A",
        },
        {
            "CodInst": "02332886",
            "NomeInstituicao": "XP INVESTIMENTOS CCTVM S.A.",
            "SegmentoTb": "Sociedade Corretora de TVM",
            "Situacao": "A",
        },
    ]


@pytest.fixture
def issuers(tmp_path) -> BankIssuers:
    data = BankIssuers(tmp_path / "bcb_ifdata", now=lambda: datetime(2026, 11, 24, 12))
    data.store("202509", parse_rows(registry_rows()))
    data.store("202606", parse_rows(registry_rows(None, "LE")))
    return data


def test_quarters():
    assert quarter_of(date(2025, 10, 1)) == "202509" and quarter_of(date(2026, 2, 1)) == "202512"
    assert quarters("202509", "202606") == ["202509", "202512", "202603", "202606"]


def test_issuer_group_by_quarter(issuers):
    # In set/2025 the two Master banks share a conglomerate; in jun/2026, liquidated, they leave it.
    then = issuers.issuer("33.923.798/0001-00", date(2025, 11, 1))
    assert (then.period, then.group, then.status, then.guarantor) == ("202509", "C0050201", "A", "FGC")
    assert {item.code for item in issuers.members("C0050201", "202509")} == {"33923798", "33884941"}
    now = issuers.issuer("33923798")
    assert (now.period, now.group, now.status) == ("202606", "33923798", "LE")
    # Older than every quarter: the first one describes it.
    assert issuers.issuer("33923798", date(2020, 1, 1)).period == "202509"
    assert [item.period for item in issuers.history("33923798")] == ["202509", "202606"]
    # The broker does not issue; "xp" starts a word of Banco XP, not of "Expansão".
    assert [item.name for item in issuers.search("xp")] == ["BANCO XP S.A."]
    assert issuers.search("41180")[0].guarantor == "FGCoop"
    assert issuers.search("33264668")[0].group_name == "BANCO XP S.A."


# API -------------------------------------------------------------------------


def headers(client, post_headers):
    return post_headers | {"X-CSRF-Token": client.cookies.get(CSRF_COOKIE_NAME)}


def application(portfolio, account, **values):
    base = {
        "portfolio_id": portfolio,
        "investment_account_id": account,
        "movement_type": "application",
        "movement_date": "2024-01-02",
        "amount": "10000.00",
        "terms": {
            "product": "CDB",
            "issuer_cnpj": "33.264.668/0001-03",
            "indexer": "cdi",
            "rate": "110",
            "maturity": "2027-01-04",
            "daily_liquidity": True,
        },
        "submission_id": "11111111-1111-4111-8111-111111111111",
    }
    return base | values


@pytest.mark.parametrize("daily", [False, True])
def test_sunday_maturity_counts_as_a_redemption_in_returns(client, app, post_headers, issuers, daily):
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    with Session(app.state.database.engine) as db:
        for day, rate in flat_cdi(date(2024, 1, 2), date(2024, 2, 5)).items():
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=rate, source="test"))
        db.commit()
    body = application(portfolio, account)
    body["terms"].update(maturity="2024-02-04", daily_liquidity=daily)
    response = client.post("/api/bank-securities/movements", headers=headers(client, post_headers), json=body)
    assert response.status_code == 201, response.text
    instrument = response.json()["instrument_id"]
    details = client.get(f"/api/bank-securities/{instrument}").json()
    summary = details["summary"]
    (event,) = details["maturities"]
    invested = Decimal(body["amount"])
    gross = Decimal(event["gross"]) / invested - 1
    net = Decimal(event["net"]) / invested - 1
    assert gross > net > 0
    assert abs(Decimal(summary["result_percentage"]) - gross) < Decimal("1e-9")
    assert abs(Decimal(summary["net_result_percentage"]) - net) < Decimal("1e-9")
    (closed,) = client.get("/api/positions/closed").json()
    assert closed["result_percentage"] == summary["net_result_percentage"]
    assert event["date"] in {point["date"] for point in details["history"]["points"]}


def test_bank_application_position_redemption_and_closing(client, app, post_headers, issuers):
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    today = date.today()
    with Session(app.state.database.engine) as db:
        for day, rate in flat_cdi(date(2023, 12, 1), today - timedelta(days=1)).items():
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=rate, source="test"))
        db.commit()

    found = client.get("/api/bank-securities/issuers/search", params={"q": "xp"}).json()
    assert found["ready"] and found["items"][0]["cnpj"] == "33264668"
    assert found["items"][0]["group"] == "C0052120" and found["items"][0]["guarantor"] == "FGC"
    master = client.get("/api/bank-securities/issuers/33923798").json()
    assert [item["group"] for item in master["history"]] == ["C0050201", "33923798"]

    created = client.post("/api/bank-securities/movements", headers=send, json=application(portfolio, account))
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["kind"], body["movement_type"], body["amount"]) == ("deposit", "application", "10000.00")
    assert (
        client.post("/api/bank-securities/movements", headers=send, json=application(portfolio, account)).status_code
        == 200
    )
    # The same terms again: the same title, a lot of its own.
    again = client.post(
        "/api/bank-securities/movements",
        headers=send,
        json=application(
            portfolio,
            account,
            movement_date="2024-03-01",
            amount="5000.00",
            submission_id="22222222-2222-4222-8222-222222222222",
        ),
    )
    assert again.json()["instrument_id"] == body["instrument_id"]
    unknown = client.post(
        "/api/bank-securities/movements",
        headers=send,
        json=application(
            portfolio,
            account,
            terms=application(portfolio, account)["terms"] | {"issuer_cnpj": "99999999"},
            submission_id="33333333-3333-4333-8333-333333333333",
        ),
    )
    assert unknown.status_code == 404 and "Banco Central" in unknown.json()["detail"]
    lca = client.post(
        "/api/bank-securities/movements",
        headers=send,
        json=application(
            portfolio,
            account,
            terms=application(portfolio, account)["terms"]
            | {
                "product": "LCA",
                "indexer": "prefixado",
                "rate": "11",
                "daily_liquidity": False,
                "maturity": "2024-12-02",
            },
            submission_id="44444444-4444-4444-8444-444444444444",
        ),
    )
    assert lca.status_code == 201, lca.text
    instrument, letter = body["instrument_id"], lca.json()["instrument_id"]

    positions = {item["instrument_id"]: item for item in client.get("/api/positions").json()}
    position = positions[instrument]
    assert (position["asset_class"], position["product"]) == ("private_credit", "deposit")
    assert position["ticker"] == "CDB XP 110% do CDI 01/2027"
    assert Decimal(position["market_value"]) > Decimal("15000") and Decimal(position["acquisition_cost"]) == 15000
    # The LCA matured on 02/12/2024: closed, not held.
    assert letter not in positions

    details = client.get(f"/api/bank-securities/{instrument}").json()
    assert (details["product"], details["daily_liquidity"], details["exempt"]) == ("CDB", True, False)
    assert details["issuer"]["cnpj"] == "33264668" and details["issuer"]["guarantor"] == "FGC"
    assert len(details["lots"]) == 2 and Decimal(details["summary"]["value"]) == Decimal(position["market_value"])
    lot = details["lots"][0]
    assert Decimal(lot["cost"]) + Decimal(lot["gain"]) == Decimal(lot["value"]) and lot["rate_bracket"]
    assert Decimal(details["summary"]["projected_maturity_value"]) > Decimal(details["summary"]["value"])
    assert details["history"]["points"][-1]["market_value"] == position["market_value"]
    # One address for every bank title: the kind comes from the title.
    assert client.get(f"/api/bank-securities/{instrument}").json()["kind"] == "deposit"
    letter_details = client.get(f"/api/bank-securities/{letter}").json()
    (maturity,) = letter_details["maturities"]
    assert letter_details["exempt"] and maturity["tax"] == "0" and Decimal(maturity["gross"]) > Decimal("10900")

    # Nothing to fetch for a bank title: the status line never shows it waiting.
    statuses = {
        item["instrument_id"]: item["status"] for item in client.get("/api/market-data/activity").json()["instruments"]
    }
    assert statuses[instrument] == statuses[letter] == "ready"

    held = client.get("/api/bank-securities").json()["items"]
    assert [item["instrument_id"] for item in held] == [instrument]
    day = (today - timedelta(days=3)).isoformat()
    estimate = client.get(
        "/api/bank-securities/available",
        params={
            "instrument_id": instrument,
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "date": day,
            "amount": "1000",
        },
    ).json()
    assert Decimal(estimate["value"]) > 15000 and Decimal(estimate["tax"]) > 0
    partial = client.post(
        "/api/bank-securities/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "movement_type": "redemption",
            "instrument_id": instrument,
            "movement_date": day,
            "amount": "1000.00",
            "withholding_tax": estimate["tax"],
            "submission_id": "55555555-5555-4555-8555-555555555555",
        },
    )
    assert partial.status_code == 201, partial.text
    too_much = client.post(
        "/api/bank-securities/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "movement_type": "redemption",
            "instrument_id": instrument,
            "movement_date": day,
            "amount": "99999.00",
            "submission_id": "66666666-6666-4666-8666-666666666666",
        },
    )
    assert too_much.status_code == 422 and "excede" in too_much.json()["detail"]
    whole = client.post(
        "/api/bank-securities/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "movement_type": "full_redemption",
            "instrument_id": instrument,
            "movement_date": day,
            "amount": "16000.00",
            "withholding_tax": "100.00",
            "submission_id": "77777777-7777-4777-8777-777777777777",
        },
    )
    assert whole.status_code == 201, whole.text
    assert not any(item["asset_class"] == "private_credit" for item in client.get("/api/positions").json())
    closed = {item["instrument_id"]: item for item in client.get("/api/positions/closed").json()}
    cdb = closed[instrument]
    assert Decimal(cdb["sales"]) == Decimal("17000") and Decimal(cdb["taxes"]) == Decimal("100") + Decimal(
        estimate["tax"]
    )
    assert Decimal(cdb["result"]) == Decimal("17000") - Decimal("15000") - Decimal(cdb["taxes"])
    assert letter in closed

    # The evolution's result adds up with Encerrados.
    evolution = client.get("/api/portfolio/evolution").json()["points"]
    total = sum(Decimal(item["result"]) for item in closed.values())
    assert abs(Decimal(evolution[-1]["result"]) - total) < Decimal("0.000001")
    assert Decimal(evolution[-1]["market_value"]) == 0

    removed = client.request(
        "DELETE", f"/api/bank-securities/movements/{whole.json()['id']}", headers=send, json={"version": 1}
    )
    assert removed.status_code == 200
    edited = client.patch(
        f"/api/bank-securities/movements/{body['id']}",
        headers=send,
        json=application(portfolio, account, amount="12000.00", version=1) | {"submission_id": None},
    )
    assert edited.status_code == 200, edited.text
    assert (edited.json()["amount"], edited.json()["version"]) == ("12000.00", 2)


def test_secondary_market_purchase_and_sale_by_unit_price(client, app, post_headers, issuers):
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    bought = date.today() - timedelta(days=200)
    # The rate of the purchase, as the note shows it: no issue date or rate needed.
    title = {
        "product": "CDB",
        "issuer_cnpj": "33923798",
        "indexer": "prefixado",
        "rate": "14",
        "maturity": (date.today() + timedelta(days=700)).isoformat(),
        "by_unit": True,
    }

    def buy(**values):
        body = application(portfolio, account, terms=title, movement_date=bought.isoformat()) | values
        return client.post("/api/bank-securities/movements", headers=send, json=body)

    # A title bought in the secondary market is operated by quantity and PU; one applied, by amount.
    assert buy().status_code == 422
    assert (
        "mercado secundário"
        in buy(amount=None, quantity="5", unit_price="1100", terms=title | {"by_unit": False}).json()["detail"]
    )
    created = buy(amount=None, quantity="5", unit_price="1100")
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["amount"], Decimal(body["quantity"]), Decimal(body["unit_price"])) == ("5500.00", 5, 1100)
    instrument = body["instrument_id"]
    assert client.get("/api/bank-securities").json()["items"][0]["by_unit"] is True

    details = client.get(f"/api/bank-securities/{instrument}").json()
    (lot,) = details["lots"]
    assert details["by_unit"] and Decimal(lot["quantity"]) == 5 and Decimal(lot["unit_price"]) == 1100
    assert Decimal(lot["cost"]) == 5500 and Decimal(details["unit_value"]) > 1100
    assert abs(Decimal(lot["value"]) - Decimal(details["unit_value"]) * 5) < Decimal("0.000001")
    assert lot["purchase_rate_label"] == "14% a.a." and details["rate_label"] == "Prefixado"

    # The same CDB again at another rate: the same title, a lot growing by its own rate.
    again = buy(
        amount=None,
        quantity="1",
        unit_price="1100",
        terms=title | {"rate": "16"},
        submission_id="99999999-9999-4999-8999-999999999990",
    )
    assert again.status_code == 201 and again.json()["instrument_id"] == instrument
    more = client.post(
        "/api/bank-securities/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "movement_type": "application",
            "instrument_id": instrument,
            "movement_date": bought.isoformat(),
            "quantity": "1",
            "unit_price": "1100",
            "submission_id": "99999999-9999-4999-8999-999999999991",
        },
    )
    assert "taxa da compra" in more.json()["detail"]
    lots = client.get(f"/api/bank-securities/{instrument}").json()["lots"]
    by_rate = {lot["purchase_rate_label"]: Decimal(lot["value"]) for lot in lots}
    # Bought the same day for the same PU: the 16% lot is worth more than a 14% unit.
    assert by_rate["16% a.a."] > by_rate["14% a.a."] / 5
    client.request("DELETE", f"/api/bank-securities/movements/{again.json()['id']}", headers=send, json={"version": 1})

    day = (date.today() - timedelta(days=3)).isoformat()
    params = {
        "instrument_id": instrument,
        "portfolio_id": portfolio,
        "investment_account_id": account,
        "date": day,
        "quantity": "2",
        "unit_price": "1000",
    }
    estimate = client.get("/api/bank-securities/available", params=params).json()
    # Sold below the price paid: a loss, no tax.
    assert Decimal(estimate["quantity"]) == 5 and Decimal(estimate["unit_value"]) > 1100
    assert Decimal(estimate["tax"]) == 0

    def sell(quantity, price, submission):
        return client.post(
            "/api/bank-securities/movements",
            headers=send,
            json={
                "portfolio_id": portfolio,
                "investment_account_id": account,
                "movement_type": "redemption",
                "instrument_id": instrument,
                "movement_date": day,
                "quantity": quantity,
                "unit_price": price,
                "submission_id": submission,
            },
        )

    assert "excede os 5" in sell("6", "1000", "88888888-8888-4888-8888-888888888881").json()["detail"]
    sold = sell("2", "1000", "88888888-8888-4888-8888-888888888882")
    assert sold.status_code == 201, sold.text
    assert sold.json()["amount"] == "2000.00"
    summary = client.get(f"/api/bank-securities/{instrument}").json()["summary"]
    assert Decimal(summary["realized"]) == 2000 - 2200 and Decimal(summary["cost"]) == 3300


# Result and time-weighted return ---------------------------------------------


def test_chained_return_ignores_when_money_came_in():
    # 1.000 that grows 10%, then 9.000 more that grow 0%: the investment
    # returned 10%, though the money gained 1% on what was applied.
    steps = [
        Step(Decimal("1000"), purchases=Decimal("1000")),
        Step(Decimal("1100")),
        Step(Decimal("10100"), purchases=Decimal("9000")),
        Step(Decimal("10100")),
    ]
    assert chained_return(steps) == Decimal("0.1")
    # Applied at the day's own value (a curve): earns nothing that day, so it
    # does not dilute what the money already there earned.
    curve = [
        Step(Decimal("1000"), purchases=Decimal("1000")),
        Step(Decimal("10010"), purchases=Decimal("9000")),
        Step(Decimal("10110")),
    ]
    assert chained_return(curve, at_value=True) == Decimal("1.01") * Decimal("10110") / Decimal("10010") - 1
    assert chained_return(curve) < chained_return(curve, at_value=True)
    # Tax withheld on a redemption is a loss only after tax.
    out = [
        Step(Decimal("1000"), purchases=Decimal("1000")),
        Step(Decimal("0"), sales=Decimal("1100"), kept=Decimal("22")),
    ]
    assert chained_return(out) == Decimal("0.1") and chained_return(out, net=True) == Decimal("0.078")
    assert chained_return([Step(Decimal("0"))]) is None


# A constant CDI that compounds, from 25/11/2025 to 25/11/2026, to the curve of
# the case reported: R$ 1.720,18 invested worth R$ 1.963,92.
CASE_CDI = Decimal("0.05323246")
CASE_REDEMPTIONS = [  # date, gross, IR withheld
    ("2026-02-11", "5000.00", "31.87"),
    ("2026-02-18", "8000.00", "53.78"),
    ("2026-02-20", "6500.00", "45.21"),
    ("2026-02-25", "10000.00", "73.03"),
    ("2026-03-02", "7200.00", "55.08"),
    ("2026-03-04", "4800.00", "37.83"),
    ("2026-03-09", "9000.00", "74.05"),
    ("2026-03-12", "6000.00", "51.44"),
    ("2026-03-16", "13750.12", "121.05"),
    ("2026-03-19", "9474.84", "85.69"),
]


def _case(client, app, post_headers, issuers):
    """A user, the CDI stored through November 2026 and a way to record on a
    100% do CDI CDB maturing in 11/2027 and read its page on 25/11/2026."""
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    with Session(app.state.database.engine) as db:
        for day, value in flat_cdi(date(2025, 9, 1), date(2026, 11, 30), CASE_CDI).items():
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=value, source="test"))
        db.commit()
    send = headers(client, post_headers)
    count = iter(range(1, 100))
    title = application(portfolio, account)["terms"] | {"rate": "100", "maturity": "2027-11-25"}

    def record(kind, day, amount, tax="0", instrument=None):
        body = {
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "movement_type": kind,
            "movement_date": day,
            "amount": amount,
            "submission_id": f"00000000-0000-4000-8000-{next(count):012d}",
        }
        if kind == "application":
            body["terms"] = title
        else:
            body |= {"instrument_id": instrument, "withholding_tax": tax}
        response = client.post("/api/bank-securities/movements", headers=send, json=body)
        assert response.status_code == 201, response.text
        return response.json()["instrument_id"]

    def details(instrument, today=date(2026, 11, 25)):
        with Session(app.state.database.engine) as db:
            user = db.exec(select(User)).one()
            return bank_details(db, user.id, instrument, None, today=today)

    return record, details


def test_cdb_weekend_keeps_friday_price_but_counts_calendar_days(client, app, post_headers, issuers):
    record, details = _case(client, app, post_headers, issuers)
    instrument = record("application", "2026-11-24", "10000")
    friday = date(2026, 11, 27)
    close = details(instrument, friday)
    for day in (28, 29):
        page = details(instrument, date(2026, 11, day))
        assert page.summary.value_date == page.position.last_trading_date == friday
        assert page.history.points == close.history.points
        assert page.history.through == friday
        assert page.position.daily_change_date == friday
        assert page.position.daily_change == close.position.daily_change > 0
        assert page.summary.value == close.summary.value
        assert page.lots[0].days == day - 24
        assert page.lots[0].iof < close.lots[0].iof
    monday = details(instrument, date(2026, 11, 30))
    assert monday.summary.value > close.summary.value
    assert len(monday.history.points) == len(close.history.points) + 1


def test_partial_redemptions_keep_the_total_result_and_chain_the_return(client, app, post_headers, issuers):
    record, details = _case(client, app, post_headers, issuers)
    instrument = record("application", "2025-11-25", "78645.04")
    for day, gross, tax in CASE_REDEMPTIONS:
        record("redemption", day, gross, tax, instrument)
    summary = details(instrument).summary
    cents = Decimal("0.01")
    assert (summary.cost.quantize(cents), summary.value.quantize(cents)) == (Decimal("1720.18"), Decimal("1963.92"))
    # Still applied (the Aplicações table), realized by the redemptions before IR, and the IR withheld.
    assert summary.unrealized.quantize(cents) == Decimal("243.74")
    assert summary.realized.quantize(cents) == Decimal("2800.10")
    assert summary.taxes_paid == Decimal("629.03") and summary.proceeds == Decimal("79724.96")
    # The result stays the total, as in Investimentos; its % is the curve's
    # over the year (14,2%), not 3.043,84 over the 78.645,04 applied (3,9%).
    assert summary.result.quantize(cents) == Decimal("3043.84")
    assert summary.result_percentage.quantize(Decimal("0.001")) == Decimal("0.142")
    assert abs(summary.result_percentage - summary.unrealized / summary.cost) < Decimal("1e-9")
    assert summary.net_result_percentage < summary.result_percentage


def test_without_redemptions_the_return_is_the_gain_over_the_cost(client, app, post_headers, issuers):
    record, details = _case(client, app, post_headers, issuers)
    instrument = record("application", "2025-11-25", "10000.00")
    summary = details(instrument).summary
    assert summary.realized == 0 and summary.taxes_paid == 0 and summary.result == summary.unrealized
    assert abs(summary.result_percentage - summary.unrealized / summary.cost) < Decimal("1e-9")
    assert summary.net_result_percentage == summary.result_percentage


def test_two_applications_chain_the_return_not_weight_it(client, app, post_headers, issuers):
    record, details = _case(client, app, post_headers, issuers)
    instrument = record("application", "2025-11-25", "1000.00")
    record("application", "2026-10-26", "9000.00")
    data = details(instrument)
    summary = data.summary
    first, second = data.lots
    # Each lot's own gain: about 14% on the first, about 1% on the second.
    assert first.gain_percentage > Decimal("0.14") and second.gain_percentage < Decimal("0.02")
    # The title returned what the first lot did, whenever the 9.000 came in;
    # the gain over what was applied (about 2,6%) mixes both by value.
    assert abs(summary.result_percentage - first.gain_percentage) < Decimal("1e-9")
    assert summary.result / summary.purchases < Decimal("0.03")
    # The Resumo's quota agrees: the 9.000 applied at the curve of the day
    # do not dilute that day's CDI (B3 sessions instead of business days
    # only regroup the same days).
    with Session(app.state.database.engine) as db:
        user = db.exec(select(User)).one()
        quota = portfolio_evolution(db, user.id, today=date(2026, 11, 25)).points[-1].quota
    assert abs(quota - 1 - summary.result_percentage) < Decimal("1e-9")


def test_fully_redeemed_shows_the_realized_after_ir_and_its_return(client, app, post_headers, issuers):
    record, details = _case(client, app, post_headers, issuers)
    instrument = record("application", "2025-11-25", "10000.00")
    record("redemption", "2026-03-02", "6000.00", "40.00", instrument)
    record("full_redemption", "2026-06-01", "4800.00", "60.00", instrument)
    data = details(instrument)
    summary = data.summary
    # No position: nothing on the curve and no cost to divide by.
    assert data.position is None and data.lots == [] and summary.cost == 0 and summary.unrealized == 0
    assert summary.result == summary.realized and summary.taxes_paid == Decimal("100")
    assert summary.net_result_percentage < summary.result_percentage
    closed = {item["instrument_id"]: item for item in client.get("/api/positions/closed").json()}[instrument]
    assert Decimal(closed["result"]) == summary.realized - Decimal("100")
    # Encerrados shows the same % as the page: after the IR withheld.
    assert abs(Decimal(closed["result_percentage"]) - summary.net_result_percentage) < Decimal("1e-9")


def test_the_issuers_liquidation_freezes_the_title_at_what_the_fgc_paid():
    rates = Curve()
    title = secondary()
    buy = priced(date(2025, 10, 21), "20", "1500", id=1)
    decree, paid_on = date(2025, 11, 18), date(2026, 2, 26)
    # Bought at a discount: the FGC pays the issuer's curve, more than the purchase's.
    fgc = movement(paid_on, "33000", "bank_redeem_all", id=2)
    days = [date(2025, 11, 17), decree, date(2026, 1, 15), date(2026, 2, 25), paid_on]
    state = replay([buy, fgc], title, rates, date(2026, 3, 2), days=days, liquidated_on=decree)
    snapshots = {day: state.snapshots[day].value.quantize(Decimal("0.01")) for day in days}
    # Until the decree, the purchase's curve; from it, what the FGC paid, without accruing.
    assert 30000 < snapshots[date(2025, 11, 17)] < 31000
    assert snapshots[decree] == snapshots[date(2026, 1, 15)] == snapshots[date(2026, 2, 25)] == 33000
    assert snapshots[paid_on] == 0 and state.realized == 33000 - 30000
    assert abs(state.unit_index(date(2026, 1, 15)) * 1500 * 20 - 33000) < Decimal("1e-20")
    # Not paid yet: the curve's value of the decree's day, frozen.
    unpaid = replay([buy], title, rates, date(2026, 3, 2), days=days, liquidated_on=decree)
    (lot,) = unpaid.open_lots()
    frozen = lot.units * unpaid.index[decree]
    assert unpaid.snapshots[decree].value == unpaid.snapshots[date(2026, 2, 25)].value == frozen


def test_a_closed_title_history_ends_five_business_days_after_it():
    from app.bank_securities.services import _days

    rates = Curve(flat_cdi(date(2024, 1, 1), date(2024, 12, 31)))
    title = terms()
    buy = movement(date(2024, 1, 2), "1000", id=1)
    # Redeemed in full on a Friday: five business days more, then nothing.
    whole = movement(date(2024, 3, 1), "1020", "bank_redeem_all", id=2)
    days = _days([buy, whole], title, rates, date(2024, 6, 3))
    assert days[0] == date(2024, 1, 2) and days[-1] == date(2024, 3, 8)
    # Still held: up to today.
    assert _days([buy], title, rates, date(2024, 6, 3))[-1] == date(2024, 6, 3)
    # Matured: five business days after the maturity.
    short = terms(maturity=date(2024, 4, 1), daily=False)
    assert _days([buy], short, rates, date(2024, 6, 3))[-1] == date(2024, 4, 8)


def test_titles_of_the_same_product_issuer_and_indexer_share_a_group():
    from app.bank_securities.services import group_of

    key, name, member = group_of(terms("cdi", "100"))
    assert key == "CDB-33264668-cdi" and name == "CDB XP · % do CDI"
    # Under the group, a title is named by what sets it apart there.
    assert member == "100% do CDI · 01/2027"
    # Any rate and maturity: the lists expand the group into its titles.
    assert key == group_of(terms("cdi", "101", maturity=date(2029, 1, 2)))[0]
    assert key != group_of(terms("cdi_spread", "100"))[0]
    assert key != group_of(terms("cdi", "100", product="LCI"))[0]
    assert group_of(secondary())[:2] == ("CDB-33923798-prefixado", "CDB Master · Prefixado")


def test_titles_of_a_group_share_its_key_in_the_list(client, app, post_headers, issuers):
    app.state.runtime.bank_issuers = issuers
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    today = date.today()
    with Session(app.state.database.engine) as db:
        for day, rate in flat_cdi(today - timedelta(days=200), today - timedelta(days=1)).items():
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=rate, source="test"))
        db.commit()
    count = iter(range(1, 100))

    def post(body):
        body = body | {"submission_id": f"00000000-0000-4000-8000-{next(count):012d}"}
        response = client.post("/api/bank-securities/movements", headers=send, json=body)
        assert response.status_code == 201, response.text
        return response.json()["instrument_id"]

    terms = application(portfolio, account)["terms"]
    first = post(application(portfolio, account, movement_date=(today - timedelta(days=150)).isoformat()))
    second = post(
        application(portfolio, account, movement_date=(today - timedelta(days=90)).isoformat())
        | {"terms": terms | {"rate": "120", "maturity": "2028-01-03"}}
    )
    assert first != second
    held = {item["instrument_id"]: item for item in client.get("/api/positions").json()}
    assert {(held[i]["group_key"], held[i]["group_name"]) for i in (first, second)} == {
        ("CDB-33264668-cdi", "CDB XP · % do CDI")
    }
    assert {held[i]["group_member_name"] for i in (first, second)} == {"110% do CDI · 01/2027", "120% do CDI · 01/2028"}
    assert client.get("/api/bank-groups/CDB-33264668-cdi").status_code == 404

    # Applied today: no earlier value, so there is no change of the day to wait for.
    third = post(
        application(portfolio, account, movement_date=today.isoformat())
        | {"terms": terms | {"rate": "130", "maturity": (today + timedelta(days=800)).isoformat()}}
    )
    held = {item["instrument_id"]: item for item in client.get("/api/positions").json()}
    assert held[first]["daily_change"] is not None and held[first]["daily_change_applies"]
    assert held[third]["daily_change"] is None and not held[third]["daily_change_applies"]
