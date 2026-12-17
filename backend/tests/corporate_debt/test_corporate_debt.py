from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlmodel import Session, select

from app.corporate_debt.details import possible_payments, value_jumps
from app.corporate_debt.ledger import CorporateLedgerError, Pricing, ScheduledEvent, replay
from app.corporate_debt.sync import synchronize_corporate
from app.market.calendar import NATIONAL
from app.models import BenchmarkQuote, DailyPrice, Instrument, Movement
from app.security import CSRF_COOKIE_NAME
from app.sources.corporate_data import (
    CorporateData,
    CurvePrice,
    DebtEvent,
    Indicative,
    SecuritizedMonth,
    parse_anbima,
    parse_events,
    parse_pu_history,
    parse_rate,
    parse_registry,
    parse_securitized,
    rate_label,
    read_values,
    short_name,
)
from tests.conftest import register


def snd(*rows: str) -> bytes:
    return ("Título - Gerado em 24/11/2026\r\n\r\n" + "\r\n".join(rows) + "\r\n").encode("latin-1")


REGISTRY_HEADER = "\t".join(
    [
        "Codigo do Ativo",
        "Empresa        ",
        "Serie",
        "Emissao",
        "Situacao",
        "ISIN",
        "Data de Emissao",
        " Data de Vencimento",
        "Data de Saida / Novo Vencimento",
        "Valor Nominal na Emissao",
        "indice",
        "Percentual Multiplicador/Rentabilidade",
        "Juros Criterio Novo - Taxa",
        "CNPJ",
        "Deb. Incent. (Lei 12.431)",
    ]
)


def registry_bytes() -> bytes:
    return snd(
        REGISTRY_HEADER,
        "\t".join(
            [
                "IPIPA6    ",
                "IPIRANGA  PRODUTOS DE PETROLEO S.A.",
                " UNI",
                " 016",
                "Registrado",
                "BRIPIPDBS066",
                "19/11/2025",
                "19/11/2030",
                "19/11/2030",
                "1000",
                "DI",
                "100",
                "0,6",
                "33337122000127",
                "N",
            ]
        ),
        "\t".join(
            [
                "PETR18    ",
                "PETROLEO BRASILEIRO S/A - PETROBRAS",
                " 1",
                " 007",
                "Registrado",
                "BRPETRDBS0A1",
                "15/01/2024",
                "15/01/2034",
                "",
                "1000",
                "IPCA",
                "100",
                "6,3874",
                "33000167000101",
                "S",
            ]
        ),
    )


def test_files_are_read():
    table = parse_registry(registry_bytes())
    rows = {row["code"]: row for row in table.to_pylist()}
    assert rows["IPIPA6"]["maturity"] == "2030-11-19" and rows["IPIPA6"]["rate"] == "0.6"
    assert rows["PETR18"]["incentivized"] == "1" and rows["PETR18"]["cnpj"] == "33000167000101"
    assert rate_label("DI", Decimal(100), Decimal("0.6")) == "CDI + 0,6%"
    assert rate_label("DI", Decimal(110), Decimal(0)) == "110% do CDI"
    assert rate_label("IPCA", Decimal(100), Decimal("6.3874")) == "IPCA + 6,3874%"
    assert short_name("IPIRANGA  PRODUTOS DE PETROLEO S.A.") == "Ipiranga Produtos de Petroleo"
    prices = parse_pu_history(
        snd(
            "Data do PU\tAtivo\tValor Nominal\tJuros\tPrêmio\tPreço Unitário\tCritério de Cálculo\tSituação\t",
            "19/11/2026\tIPIPA6\t1.000,000000\t-  \t-\t1.000,000000\tPadrão - SND\tReg.\t",
            "18/11/2026\tIPIPA6\t1.000,000000\t71,339654\t-\t1.071,339654\tPadrão - SND\tReg.\t",
        )
    )
    assert [(p.day, p.interest, p.price) for p in prices] == [
        (date(2026, 11, 18), Decimal("71.339654"), Decimal("1071.339654")),
        (date(2026, 11, 19), None, Decimal("1000")),
    ]
    events = parse_events(
        snd(
            "Data\tAtivo\tTipo de Evento\tPU   de Evento\t Situação\tLiquidação\t",
            "19/11/2026\tIPIPA6\tJuros\t71,909217\tRegistrado\tLIQUIDADO\t",
            "6/4/2026\tAALR13\tAmortização\t137,50026973\tRegistrado\tNÃO LIQUIDADO\t",
            "7/5/2026\tAALR13\tevento generico\t212,2745913\tRegistrado\tLIQUIDADO\t",
        )
    )
    assert [(e.day, e.kind, e.amount, e.settled) for e in events] == [
        (date(2026, 4, 6), "amortization", Decimal("137.50026973"), False),
        (date(2026, 5, 7), "other", Decimal("212.2745913"), True),
        (date(2026, 11, 19), "interest", Decimal("71.909217"), True),
    ]
    anbima = parse_anbima(
        (
            "ANBIMA\r\n\r\nCódigo@Nome@Repac./  Venc.@Índice/ Correção@Taxa de Compra@Taxa de Venda@"
            "Taxa Indicativa@Desvio Padrão@Min@Max@PU@% PU Par / % VNE@Duration@% Reune@NTN-B\r\n"
            "IPIPA6@IPIRANGA (*)@19/11/2030@DI + 0,6%@0,65@0,35@0,519@0,03@0,48@0,55@1002,261934@"
            "100,2262@706,96@@\r\n"
        ).encode("latin-1"),
        date(2026, 11, 19),
    )
    assert anbima.to_pylist()[0] | {"day": None} == {
        "code": "IPIPA6",
        "day": None,
        "rate": "0.519",
        "price": "1002.261934",
        "par": "100.2262",
        "index": "DI + 0,6%",
    }


@pytest.mark.parametrize(
    "text, expected",
    [
        ("100% CDI", ("cdi", Decimal(100))),
        ("95% CDI", ("cdi", Decimal(95))),
        ("CDI", ("cdi", Decimal(100))),
        ("CDI + 5,0000% a.a.", ("cdi_spread", Decimal("5.0000"))),
        ("100% CDI + 5% a.a.", ("cdi_spread", Decimal(5))),
        ("DI + 3%", ("cdi_spread", Decimal(3))),
        ("IPCA + 1,1500 %", ("ipca", Decimal("1.1500"))),
        ("10% a.a. +  IPCA", ("ipca", Decimal(10))),
        ("PRÉ 12% a.a", ("prefixado", Decimal(12))),
        ("8,00% a.a. + IGP-M", None),
        ("TR + 8%", None),
        (None, None),
    ],
)
def test_cvm_rates(text, expected):
    assert parse_rate(text) == expected


def movement(
    day: date, quantity: str, price: str, kind: str = "debt_buy", *, id: int, account: int = 1, tax: str = "0"
) -> Movement:
    return Movement(
        id=id,
        user_id=1,
        instrument_id=1,
        portfolio_id=1,
        investment_account_id=account,
        submission_id=str(id),
        movement_date=day,
        movement_type=kind,
        quantity=Decimal(quantity),
        unit_price=Decimal(price),
        withholding_tax=Decimal(tax),
    )


def scheduled(day: date, kind: str, amount: str, settled: bool = True, record: date | None = None) -> ScheduledEvent:
    return ScheduledEvent(DebtEvent(day, kind, kind.title(), Decimal(amount), settled), record or day)


def test_debenture_payments_amortization_and_maturity():
    marks = {date(2026, 1, 2): Decimal("1010"), date(2026, 6, 30): Decimal("1060"), date(2026, 7, 2): Decimal("505")}
    curve = {date(2026, 6, 30): Decimal("1050"), date(2026, 7, 1): Decimal("1050")}
    pricing = Pricing(marks=marks, curve=curve)
    buys = [movement(date(2026, 1, 2), "10", "1000", id=1), movement(date(2026, 7, 1), "5", "1050", id=2)]
    events = [
        scheduled(date(2026, 7, 1), "interest", "50"),
        scheduled(date(2026, 7, 1), "amortization", "500"),
        scheduled(date(2026, 8, 3), "interest", "5", settled=False),
        scheduled(date(2027, 1, 4), "maturity", "500"),
    ]
    state = replay(buys, events, pricing, False, date(2026, 12, 1), days=[date(2026, 7, 2)])
    # The purchase of 01/07 does not receive that day's payments.
    interest, amortization = state.payments
    assert (interest.quantity, interest.gross, interest.cost) == (10, 500, 0)
    # 500 of a unit worth 1.050 on the curve the day before: that share of the cost.
    assert amortization.gross == 5000 and abs(amortization.cost - Decimal(10000) * 500 / 1050) < Decimal("1e-20")
    assert amortization.tax > 0 and interest.tax == Decimal("0.225") * 500  # 180 days: 22,5%
    (unpaid,) = state.unpaid
    assert (unpaid.day, unpaid.quantity) == (date(2026, 8, 3), 15)
    assert state.snapshots[date(2026, 7, 2)].value == 15 * Decimal("505")
    exempt = replay(buys, events, pricing, True, date(2026, 12, 1))
    assert all(payment.tax == 0 for payment in exempt.payments)
    matured = replay(buys, events, pricing, False, date(2027, 2, 1))
    assert matured.quantity == 0 and matured.closed_on == date(2027, 1, 4) and matured.payments[-1].gross == 7500
    late = movement(date(2027, 1, 10), "1", "500", "debt_sell", id=3)
    with pytest.raises(CorporateLedgerError, match="resgatado"):
        replay([*buys, late], events, pricing, False, date(2027, 2, 1), exact={3})


def test_debenture_bought_at_a_discount_earns_its_own_rate():
    """Bought in the secondary market at 85% of the PU par: no gain on day
    one; the discount closes by maturity."""
    issue, maturity = date(2026, 1, 1), date(2028, 1, 1)
    curve = {issue + timedelta(days=n): Decimal(1000) + n for n in range(0, 731)}
    day = date(2026, 7, 2)  # 548 days to maturity
    buy = movement(day, "10", str(curve[day] * Decimal("0.85")), id=1)
    pricing = Pricing(marks=curve, curve=curve, maturity=maturity, purchase_curve=True)
    state = replay([buy], [], pricing, False, date(2027, 12, 31))
    (lot,) = state.open_lots()
    assert pricing.purchase_value(lot, day) == buy.unit_price
    # Half the days to maturity left: the ratio to the PU par is the square root of 0,85.
    halfway = day + (maturity - day) / 2
    assert abs(pricing.purchase_value(lot, halfway) - curve[halfway] * Decimal("0.85").sqrt()) < Decimal("1e-9")
    assert abs(pricing.purchase_value(lot, maturity) - curve[maturity]) < Decimal("1e-9")
    assert state.value(pricing, day) == 10 * buy.unit_price

    # On the issue's curve, the PU par: the discount paid shows against it.
    assert state.issue_value(pricing, day) == 10 * curve[day]


def test_securitized_values_by_the_monthly_report():
    # The securitizer's value per certificate at each month's end.
    marks = {date(2026, 1, 31): Decimal("1010"), date(2026, 2, 28): Decimal("950"), date(2026, 3, 31): Decimal("960")}
    pricing = Pricing(marks=marks, curve=marks)
    buy = movement(date(2026, 1, 15), "10", "1000", id=1)
    events = [scheduled(date(2026, 2, 28), "interest", "70", record=date(2026, 2, 1))]
    state = replay(
        [buy],
        events,
        pricing,
        True,
        date(2026, 6, 1),
        maturity=date(2026, 12, 31),
        days=[date(2026, 1, 20), date(2026, 2, 10), date(2026, 3, 5)],
    )
    # Before the first report after the purchase: the price paid; then each month's value, carried.
    assert state.snapshots[date(2026, 1, 20)].value == 10000
    assert state.snapshots[date(2026, 2, 10)].value == 10100
    assert state.snapshots[date(2026, 3, 5)].value == 9500
    assert state.payments[0].tax == 0 and state.income == 700
    # No maturity payment reported: the last value, estimated.
    done = replay([buy], events, pricing, True, date(2027, 1, 10), maturity=date(2026, 12, 31))
    assert done.quantity == 0 and done.payments[-1].source == "estimated" and done.payments[-1].gross == 9600
    months = [
        SecuritizedMonth(date(2026, m, 1), Decimal(q), Decimal(v), Decimal(i), Decimal(0))
        for m, q, v, i in (
            (5, 100, "106000", "0"),
            (6, 100, "107000", "0"),
            (7, 100, "102000", "0"),
            (8, 345, "507000", "0"),
            (9, 345, "510000", "0"),
        )
    ]
    assert possible_payments(months) == [date(2026, 7, 1)]
    # August mixes another series: the value jumps 45% and the quantity changes.
    (jump,) = value_jumps(months)
    assert (jump.month, jump.before, jump.quantity_after) == (date(2026, 8, 1), Decimal("1020"), Decimal(345))


def report(month: int, quantity, value, interest="0", paid_in=None, year=2026) -> SecuritizedMonth:
    number = lambda item: Decimal(str(item)) if item is not None else None  # noqa: E731
    return SecuritizedMonth(
        date(year, month, 1), number(quantity), number(value), number(interest), Decimal(0), number(paid_in)
    )


def test_securitized_value_per_certificate_or_of_the_series():
    # A series paid in by parts whose report gives the value per certificate
    # and the interest of the series: the quantity grows, the value stays.
    by_unit = read_values(
        [
            report(1, 17000, "1002.91", paid_in=17_000_000),
            report(2, 35000, "1001.45", "507000", 35_000_000),
            report(3, 80000, "1002.07", "1200000", 80_000_000),
        ]
    )
    assert [month.value_is_unit for month in by_unit] == [True, True, True]
    assert [month.unit_value for month in by_unit] == [Decimal("1002.91"), Decimal("1001.45"), Decimal("1002.07")]
    assert by_unit[2].unit_interest == 15 and value_jumps(by_unit) == []
    # The series' total: the same three clues read the other way.
    by_total = read_values([report(1, 1000, "1006000", "73000", 1_000_000), report(2, 1000, "1016000")])
    assert [month.unit_value for month in by_total] == [Decimal(1006), Decimal(1016)]
    # The amount paid in of the whole issue, not the series': it does not
    # count, and the interest tells the value is the series'.
    issue_wide = read_values([report(7, 15, "137575.62", "953.59", 520_470_630)])
    assert not issue_wide[0].value_is_unit
    # Cents per certificate is no price; a month with no clue follows its
    # neighbors, even when the series changes how it reports.
    switching = read_values(
        [
            report(1, 53, "8367019.14"),
            report(2, 53, "8350000", "70000"),
            report(3, 9000, "1242.62", "90000"),
            report(4, 9000, "1240.10"),
            report(5, 14503, "83.15"),
        ]
    )
    assert [month.value_is_unit for month in switching] == [False, False, True, True, True]
    # No clue in the whole series: the value is the series' total.
    assert [month.unit_value for month in read_values([report(1, 200, "211000"), report(2, 200, "212000")])] == [
        Decimal(1055),
        Decimal(1060),
    ]
    # Kept in the instrument's metadata.
    assert SecuritizedMonth.from_metadata(by_unit[0].as_metadata()) == by_unit[0]


# API ---------------------------------------------------------------------------------


def headers(client, post_headers):
    return post_headers | {"X-CSRF-Token": client.cookies.get(CSRF_COOKIE_NAME)}


def cvm_zip() -> bytes:
    classe = (
        "CNPJ_Emissora;Codigo_Identificacao_Certificado;Data_Referencia;Versao;Classe;Numero_Serie;Tipo_Oferta;"
        "Codigo_CETIP;Codigo_ISIN;Data_Vencimento;Situacao;Total_Integralizado;Taxa_Juros;"
        "Pagamento_Periodicidade;Pagamento_Mes_Base;Quantidade_Certificados;Valor_Certificados;Rendimentos;"
        "Amortizacoes\n"
    )
    for month, value, interest in (
        ("2026-01-01", "1006000", "73000"),
        ("2026-02-01", "1016000", "0"),
        ("2026-03-01", "1028000", "0"),
    ):
        classe += (
            f"02.773.542/0001-22;BRAPCSCRA0M6;{month};1;Sênior;2;Público;CRA019003V2;BRAPCSCRA0M6;2029-07-16;"
            f"Adimplente;1000000;100,0000% CDI;Semestral;2026-01-31;1000;{value};{interest};0.00\n"
        )
    geral = "CNPJ_Emissora;Codigo_Identificacao_Certificado;Companhia_Emissora\n02.773.542/0001-22;BRAPCSCRA0M6;OPEA SECURITIZADORA S/A\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("inf_mensal_cra_classe_2026.csv", classe.encode("latin-1"))
        archive.writestr("inf_mensal_cra_geral_2026.csv", geral.encode("latin-1"))
    return buffer.getvalue()


def sessions(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if NATIONAL.is_session(day):
            days.append(day)
        day += timedelta(days=1)
    return days


def test_debenture_and_cra_through_the_api(client, app, post_headers, monkeypatch):
    data: CorporateData = app.state.runtime.corporate_data
    data.store("snd_registry", parse_registry(registry_bytes()))
    data.store("cvm_cra_2026", parse_securitized(cvm_zip(), "CRA"))
    today = date.today()
    curve = [
        CurvePrice(day, Decimal(1000), Decimal(n), None, Decimal(1000 + n))
        for n, day in enumerate(sessions(date(2026, 1, 2), today))
    ]
    monkeypatch.setattr(data, "curve_prices", lambda code, start, end: [p for p in curve if start <= p.day <= end])
    # ANBIMA's indicative price is kept, not used: the debenture is valued on the curve.
    monkeypatch.setattr(
        data,
        "indicatives",
        lambda code, start: [Indicative(curve[-1].day, Decimal("2000"), Decimal("0.5"), Decimal("150"))],
    )
    monkeypatch.setattr(
        data, "events", lambda code, end: [DebtEvent(date(2026, 5, 19), "interest", "Juros", Decimal("64.19"), True)]
    )
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    with Session(app.state.database.engine) as db:
        for day in sessions(date(2025, 12, 1), today - timedelta(days=1)):
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=Decimal("0.040168"), source="test"))
        db.commit()

    found = client.get("/api/corporate-debt/search", params={"q": "ipiranga", "kind": "debenture"}).json()
    assert found["ready"] and found["items"][0]["code"] == "IPIPA6"
    assert found["items"][0]["rate_label"] == "CDI + 0,6%" and not found["items"][0]["exempt"]
    quote = client.get(
        "/api/corporate-debt/quote", params={"kind": "debenture", "code": "IPIPA6", "date": "2026-01-05"}
    ).json()
    assert quote["source"] == "curve" and Decimal(quote["price"]) == 1001
    bought = client.post(
        "/api/corporate-debt/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "kind": "debenture",
            "code": "ipipa6",
            "movement_type": "purchase",
            "movement_date": "2026-01-05",
            "unit_price": "1001",
            "quantity": "10",
            "submission_id": "11111111-1111-4111-8111-111111111111",
        },
    )
    assert bought.status_code == 201, bought.text
    debenture = bought.json()["instrument_id"]
    assert synchronize_corporate(app.state.database, debenture, data, download=True)
    with Session(app.state.database.engine) as db:
        assert db.get(Instrument, debenture).asset_class == "corporate_bond"

    cra = client.get("/api/corporate-debt/search", params={"q": "opea", "kind": "securitized"}).json()["items"]
    assert [(item["code"], item["indexer"], item["product"]) for item in cra] == [("CRA019003V2", "cdi", "CRA")]
    bought_cra = client.post(
        "/api/corporate-debt/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "kind": "securitized",
            "code": "CRA019003V2",
            "movement_type": "purchase",
            "movement_date": "2025-12-15",
            "unit_price": "1060",
            "quantity": "5",
            "submission_id": "22222222-2222-4222-8222-222222222222",
        },
    )
    assert bought_cra.status_code == 201, bought_cra.text
    certificate = bought_cra.json()["instrument_id"]
    # The sync ends in a state: ready, or an error when CVM does not list the title.
    monkeypatch.setattr(data, "ensure_securitized", lambda refresh=True: True)
    status = lambda: next(  # noqa: E731
        item for item in client.get("/api/market-data/status").json() if item["instrument_id"] == certificate
    )
    with monkeypatch.context() as patch:
        patch.setattr(data, "securitized", lambda code: None)
        assert not synchronize_corporate(app.state.database, certificate, data, download=True)
        assert status()["status"] == "error" and status()["last_error"]
    assert synchronize_corporate(app.state.database, certificate, data, download=True)
    assert status()["status"] == "ready" and status()["last_error"] is None

    positions = {item["instrument_id"]: item for item in client.get("/api/positions").json()}
    assert positions[debenture]["asset_class"] == "corporate_bond"
    assert Decimal(positions[debenture]["distributions_accounted"]) == Decimal("641.9")
    assert positions[certificate]["asset_class"] == "securitized_credit" and positions[certificate]["product"] == "CRA"
    details = client.get(f"/api/corporate-debt/{debenture}").json()
    summary = details["summary"]
    assert details["rate_label"] == "CDI + 0,6%" and summary["price_source"] == "curve"
    # Bought on the issue's curve: the curve of the purchase is the same.
    assert Decimal(summary["price"]) == curve[-1].price
    assert Decimal(summary["market_value"]) == Decimal(summary["issue_value"]) == 10 * curve[-1].price
    with Session(app.state.database.engine) as db:
        last = db.exec(
            select(DailyPrice).where(DailyPrice.instrument_id == debenture).order_by(DailyPrice.trading_date.desc())
        ).first()
        assert last.close == curve[-1].price and '"indicative": "2000"' in last.raw_data
    assert [(p["kind"], p["date"], p["gross"]) for p in details["payments"]] == [("interest", "2026-05-19", "641.9")]
    # One address for debentures, CRI and CRA: the kind comes from the title.
    assert client.get(f"/api/corporate-debt/{debenture}").json()["kind"] == "debenture"
    cra_details = client.get(f"/api/corporate-debt/{certificate}").json()
    assert cra_details["exempt"] and cra_details["indexer"] == "cdi"
    # January's interest of the CVM report: 73 per certificate, on the month's last day.
    assert [(p["date"], p["unit_value"], p["source"]) for p in cra_details["payments"]] == [("2026-01-31", "73", "cvm")]
    # Valued by March's report: 1.028.000 over 1.000 certificates.
    summary = cra_details["summary"]
    assert (summary["price_source"], summary["price_date"], Decimal(summary["market_value"])) == (
        "cvm",
        "2026-03-31",
        Decimal(5 * 1028),
    )
    assert cra_details["value_jumps"] == []

    estimate = client.get(
        "/api/corporate-debt/available",
        params={
            "kind": "debenture",
            "code": "IPIPA6",
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "date": "2026-06-01",
            "price": "1100",
            "sell_all": True,
        },
    ).json()
    assert Decimal(estimate["quantity"]) == 10 and Decimal(estimate["tax"]) > 0
    sold = client.post(
        "/api/corporate-debt/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "kind": "debenture",
            "code": "IPIPA6",
            "movement_type": "sale",
            "movement_date": "2026-06-01",
            "unit_price": "1100",
            "sell_all": True,
            "withholding_tax": estimate["tax"],
            "submission_id": "33333333-3333-4333-8333-333333333333",
        },
    )
    assert sold.status_code == 201, sold.text
    closed = {item["instrument_id"]: item for item in client.get("/api/positions/closed").json()}
    assert Decimal(closed[debenture]["sales"]) == 11000
    assert Decimal(closed[debenture]["result"]) == 11000 - 10010 + Decimal("641.9") - Decimal(
        closed[debenture]["taxes"]
    )
    typed = client.post(
        "/api/corporate-debt/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "kind": "debenture",
            "code": "IPIPA6",
            "movement_type": "interest",
            "movement_date": "2026-06-01",
            "unit_price": "1",
            "quantity": "1",
            "submission_id": "44444444-4444-4444-8444-444444444444",
        },
    )
    assert typed.status_code == 422
    evolution = client.get("/api/portfolio/evolution").json()["points"]
    assert evolution and Decimal(evolution[-1]["market_value"]) > 0
    removed = client.request(
        "DELETE", f"/api/corporate-debt/movements/{sold.json()['id']}", headers=send, json={"version": 1}
    )
    assert removed.status_code == 200
    with Session(app.state.database.engine) as db:
        assert db.exec(select(Movement).where(Movement.deleted_at.is_(None))).all()


def test_the_costs_of_a_sale_come_off_its_result():
    buy = movement(date(2026, 1, 2), "10", "1000", id=1)
    sale = movement(date(2026, 6, 1), "10", "1100", "debt_sell", id=2, tax="90")
    sale.fees = Decimal("25.50")
    state = replay([buy, sale], [], Pricing(), False, date(2026, 6, 2))
    assert state.proceeds == Decimal("10974.50")
    assert state.realized == Decimal("974.50") and state.taxes == 90
    flow = state.flows[date(2026, 6, 1)]
    assert (flow.sales, flow.kept) == (Decimal("10974.50"), 90)


@pytest.mark.parametrize("marked", [True, False])
def test_a_debenture_bought_today_has_no_change_of_the_day(client, app, post_headers, monkeypatch, marked):
    data: CorporateData = app.state.runtime.corporate_data
    data.store("snd_registry", parse_registry(registry_bytes()))
    today = date.today()
    curve = [
        CurvePrice(day, Decimal(1000), Decimal(n), None, Decimal(1000 + n))
        for n, day in enumerate(sessions(today - timedelta(days=30), today if marked else today - timedelta(days=1)))
    ]
    monkeypatch.setattr(data, "curve_prices", lambda code, start, end: [p for p in curve if start <= p.day <= end])
    monkeypatch.setattr(data, "indicatives", lambda code, start: [])
    monkeypatch.setattr(data, "events", lambda code, end: [])
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    bought = client.post(
        "/api/corporate-debt/movements",
        headers=headers(client, post_headers),
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "kind": "debenture",
            "code": "IPIPA6",
            "movement_type": "purchase",
            "movement_date": today.isoformat(),
            "unit_price": "1001",
            "quantity": "10",
            "submission_id": "11111111-1111-4111-8111-111111111111",
        },
    )
    assert bought.status_code == 201, bought.text
    synchronize_corporate(app.state.database, bought.json()["instrument_id"], data, download=True)
    row = client.get("/api/positions").json()[0]
    assert row["daily_change"] is None and not row["daily_change_applies"]
