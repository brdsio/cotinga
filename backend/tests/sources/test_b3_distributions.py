from datetime import date
from decimal import Decimal
from uuid import uuid4

import httpx
from sqlmodel import Session, select

from app.market.data import synchronize_instrument
from app.models import CorporateAction, SourceDocument
from app.sources import b3_distributions
from app.sources.b3_distributions import B3DistributionClient
from app.sources.yahoo import YahooFinanceClient
from tests.conftest import register
from tests.listed.test_investments import headers, trade_payload

# Yahoo chart values and the matching CSMG3 rows from the B3 notices.
EVENTS = (
    ("2026-03-09", 3269295, "08:29:14", 1773061200, 0.001815, "0,00181492880", "DIVIDENDO", "25/02/2026", ""),
    (
        "2026-03-24",
        3289746,
        "09:06:50",
        1774357200,
        0.468386,
        "0,46838596220",
        "JRS CAP PROPRIO",
        "12/03/2026",
        "11/05/2026",
    ),
    (
        "2026-06-24",
        3402461,
        "08:43:38",
        1782306000,
        0.375874,
        "0,37587356170",
        "JRS CAP PROPRIO",
        "18/06/2026",
        "17/08/2026",
    ),
    (
        "2026-09-22",
        3490340,
        "08:43:17",
        1790082000,
        0.255646,
        "0,25564633130",
        "JRS CAP PROPRIO",
        "10/09/2026",
        "09/11/2026",
    ),
)


def test_csmg3_trade_imports_one_dividend_and_three_jcp(client, app, post_headers, monkeypatch):
    class TestDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 9)

    monkeypatch.setattr(b3_distributions, "date", TestDate)
    monkeypatch.setattr("app.market.official_distributions.date", TestDate)
    monkeypatch.setattr("app.listed.analytics.date", TestDate)

    def yahoo_response(request):
        assert request.url.path.endswith("/CSMG3.SA")
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {"currency": "BRL", "exchangeTimezoneName": "America/Sao_Paulo"},
                            "events": {
                                "dividends": {str(row[3]): {"amount": row[4], "date": row[3]} for row in EVENTS}
                            },
                        }
                    ]
                }
            },
        )

    unavailable = False

    def b3_response(request):
        if unavailable:
            return httpx.Response(503)
        params = request.url.params
        assert params["agencia"] == "18"
        if request.url.path.endswith("/ListarTitulosNoticias"):
            assert params["palavra"] == "proventos"
            assert params["dataInicial"] == params["dataFinal"]
            day, news_id, time, *_ = next(row for row in EVENTS if row[0] == params["dataInicial"])
            title = f"{b3_distributions.TITLE} {date.fromisoformat(day):%d/%m/%Y}"
            return httpx.Response(
                200,
                json=[
                    {
                        "NwsMsg": {
                            "id": news_id,
                            "dateTime": f"{day} {time}",
                            "headline": title,
                        }
                    }
                ],
            )
        day, _, _, _, _, gross, kind, approved, payment = next(
            row for row in EVENTS if str(row[1]) == params["idNoticia"]
        )
        return httpx.Response(
            200,
            text=(
                f'<pre id="conteudoDetalhe">{b3_distributions.TITLE} {date.fromisoformat(day):%d/%m/%Y}\n'
                "EMPRESA: COPASA - (NM)\n"
                f"BRCSMGACNOR5 CSMG3        ON     {kind} APROVADO: {approved}\n"
                f"                                                VLR PROV: {gross}\n"
                + (f"                                                PREV PAG: {payment}\n" if payment else "")
                + "EMPRESA: OUTRA\nBREMBJACNOR1 EMBJ3        ON     DIVIDENDO APROVADO: 12/03/2026\n"
                "                                                VLR PROV: 0,46838596220\n</pre>"
            ),
        )

    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    payload = trade_payload(portfolio["id"], account["id"], str(uuid4()), "100", "2026-02-13")
    payload["ticker"] = "CSMG3"
    response = client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    assert response.status_code == 201, response.text
    instrument_id = response.json()["instrument_id"]

    with (
        httpx.Client(transport=httpx.MockTransport(yahoo_response)) as yahoo,
        httpx.Client(transport=httpx.MockTransport(b3_response)) as b3,
    ):

        def sync():
            return synchronize_instrument(
                app.state.database,
                instrument_id,
                start=date(2026, 2, 13),
                end=date(2026, 11, 9),
                client=YahooFinanceClient(yahoo),
                distribution_client=B3DistributionClient(b3),
            )

        assert sync()
        unavailable = True
        assert sync()

    data = client.get(f"/api/listed/{instrument_id}").json()
    events = sorted(data["history"]["events"], key=lambda event: event["date"])
    events = [event for event in events if event.get("action_id")]
    assert [event["type"] for event in events] == ["dividend", "jcp", "jcp", "jcp"]
    assert events[0]["withholding"] is None
    assert Decimal(events[0]["net_amount"]) == Decimal("0.181492880")
    for event, row in zip(events[1:], EVENTS[1:], strict=True):
        gross = Decimal(row[5].replace(",", ".")) * 100
        assert event["tax_treatment"] == "estimated"
        assert Decimal(event["withholding"]) == gross * Decimal("0.175")
        assert Decimal(event["net_amount"]) == gross * Decimal("0.825")
    # Each notice item is an event of its own; Yahoo's events of those days
    # are superseded, and a copy of every notice is kept (they expire).
    assert all(event["source"] == "b3_notice" for event in events)
    origin = events[1]["origin"]
    assert [item["source"] for item in origin["sources"]] == ["b3_notice"]
    assert origin["type_confirmed"]
    assert origin["sources"][0]["url"].startswith(b3_distributions.BASE_URL)
    with Session(app.state.database.engine) as db:
        actions = db.exec(select(CorporateAction)).all()
        assert (
            sorted((a.source, a.status) for a in actions)
            == [("b3_notice", "active")] * 4 + [("yahoo", "superseded")] * 4
        )
        documents = db.exec(select(SourceDocument)).all()
        assert len(documents) == 4 and all(
            d.content and d.content.startswith(b'<pre id="conteudoDetalhe">') for d in documents
        )
    document = client.get(f"/api/source-documents/{origin['sources'][0]['document_id']}")
    assert document.status_code == 200 and "conteudoDetalhe" in document.text
    # Third-party HTML never runs in the app's origin.
    assert "sandbox" in document.headers["content-security-policy"]


def test_jcp_tax_follows_the_first_of_credit_and_payment():
    from app.sources.b3_distributions import Distribution

    def jcp(approved, payment):
        return Distribution("BRFICTACNPR1", "FICT4", "jcp", Decimal("1"), approved, payment, "https://b3").withholding

    assert jcp(date(2025, 12, 11), date(2026, 3, 20)) == Decimal("0.15")  # Credited when declared, in 2025.
    assert jcp(date(2026, 8, 6), date(2026, 12, 21)) == Decimal("0.175")
    assert jcp(None, date(2025, 11, 30)) == Decimal("0.15")
    assert jcp(None, None) is None
    assert Distribution("BRFICTACNPR1", "FICT4", "dividend", Decimal("1"), None, None, "https://b3").withholding is None
