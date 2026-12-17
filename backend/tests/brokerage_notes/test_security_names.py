"""Older notes name securities by trading name; the investor confirms tickers.

Notes and registry answers are invented; only the layout follows the old
SINACOR notes (XP until 2018).
"""

from __future__ import annotations

import base64
import json
from datetime import date
from decimal import Decimal

import httpx

from app.brokerage_notes.importer import apply_ticker_choices, plan_note
from app.brokerage_notes.parser import parse_pdf
from app.brokerage_notes.security_names import B3Registry, TickerSuggestion
from app.sources.b3_names import security_key, split_specification
from tests.conftest import ORIGIN, register
from tests.listed.test_investments import headers
from tests.sinacor_factory import Deal, Note, note_pdf

D = Decimal
BASE = {"Origin": ORIGIN, "Content-Type": "application/json"}
BTG = "43.815.158/0001-22"


def _files(*documents: bytes):
    return [{"name": f"nota-{i}.pdf", "document": base64.b64encode(d).decode()} for i, d in enumerate(documents)]


def test_legacy_layout_reads_glued_headers_and_itemized_exchange_fees():
    [note] = parse_pdf(note_pdf(Note([Deal("C", "FICTICIA ON NM", 100, "10.00")], legacy=True)))
    assert [(line.side, line.market, line.specification, line.ticker) for line in note.lines] == [
        ("C", "VISTA", "FICTICIA ON NM", None)
    ]
    # "Total Bovespa / Soma" is printed as zero; emolumentos carry the fee.
    assert note.exchange_fees == D("0.50") and note.brokerage_fees == D("4.96")
    plan = plan_note(note)
    assert plan.issues == []
    assert [(m.ticker, m.specification, m.fees) for m in plan.movements] == [(None, "FICTICIA ON", D("8.01"))]
    apply_ticker_choices([note], {"FICTICIA ON": "FICT3"})
    plan = plan_note(note)
    assert plan.issues == [] and plan.costs == D("8.01")
    assert [(m.ticker, m.quantity, m.fees) for m in plan.movements] == [("FICT3", 100, D("8.01"))]


def test_specification_splits_name_and_class_ignoring_markers():
    assert split_specification("EMPRESA FICT PN N2") == ("EMPRESA FICT", "PN")
    assert split_specification("FUNDO TESTE UNT ED N2 #") == ("FUNDO TESTE", "UNT")
    assert split_specification("ISHARES ABCD CI") == ("ISHARES ABCD", "CI")
    assert security_key("FICTICIA  ON NM #") == "FICTICIA ON"


def test_markers_after_the_class_do_not_split_one_security():
    # Segment and ex-rights markers vary between notes for the same security.
    keys = {security_key(spec) for spec in ("FUNDO TESTE UNT N2", "FUNDO TESTE UNT ED N2", "FUNDO TESTE UNT EJ N2 #")}
    assert keys == {"FUNDO TESTE UNT"}
    # A different printed name is a different security until the investor says otherwise.
    assert security_key("FUNDO TESTEX UNT N2") == "FUNDO TESTEX UNT"
    # Without a class nothing is cut.
    assert security_key("FICTICIA NM") == "FICTICIA NM"
    document = note_pdf(
        Note([Deal("C", "FICTICIA ON NM", 100, "10.00"), Deal("C", "FICTICIA ON ED NM", 50, "10.00")], legacy=True)
    )
    [note] = parse_pdf(document)
    plan = plan_note(note)
    assert [(m.specification, m.quantity) for m in plan.movements] == [("FICTICIA ON", 150)]


def _registry(companies: dict[str, list[dict]], codes: dict[str, list[str]], calls: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        method, encoded = request.url.path.rsplit("/", 2)[-2:]
        params = json.loads(base64.b64decode(encoded))
        calls.append(params.get("company", params.get("codeCVM")))
        if method == "GetInitialCompanies":
            return httpx.Response(200, json={"results": companies.get(params["company"], [])})
        return httpx.Response(200, json={"otherCodes": [{"code": c} for c in codes[params["codeCVM"]]]})

    return B3Registry(httpx.Client(transport=httpx.MockTransport(handler)))


def test_registry_uses_the_share_class_to_pick_among_similar_names():
    companies = {
        "CIA FICTICI": [
            {
                "codeCVM": "1",
                "issuingCompany": "FCTA",
                "tradingName": "FICTICIA A",
                "companyName": "CIA FICTICIA DO NORTE",
            },
            {
                "codeCVM": "2",
                "issuingCompany": "FCTB",
                "tradingName": "FICTICIA B",
                "companyName": "CIA FICTICIA DO SUL",
            },
        ]
    }
    registry = _registry(companies, {"1": ["FCTA3"], "2": ["FCTB3", "FCTB4"]}, calls := [])
    assert registry.suggest("CIA FICTICI PN N2") == [TickerSuggestion("FCTB4", "CIA FICTICIA DO SUL")]
    assert {s.ticker for s in registry.suggest("CIA FICTICI ON NM")} == {"FCTA3", "FCTB3"}
    assert "CIA FICTICI" in calls


def test_registry_prefers_exact_trading_name_and_suggests_etf_codes_offline():
    companies = {
        "TESTE": [
            {"codeCVM": "1", "issuingCompany": "TSTE", "tradingName": "TESTE", "companyName": "TESTE PARTICIPACOES SA"},
            {"codeCVM": "2", "issuingCompany": "TSTG", "tradingName": "TESTEGEST", "companyName": "TESTE GESTAO SA"},
        ]
    }
    registry = _registry(companies, {"1": ["TSTE3"], "2": ["TSTG3"]}, calls := [])
    assert [s.ticker for s in registry.suggest("TESTE ON NM")] == ["TSTE3"]
    calls.clear()
    assert registry.suggest("ISHARES ABCD CI") == [TickerSuggestion("ABCD11", "")]
    assert calls == []  # funds are not in the company registry
    assert registry.suggest("FUNDO SEM CODIGO CI") == []


def test_the_company_type_is_not_part_of_the_key():
    assert security_key("TECNISA S.A. ON NM") == security_key("TECNISA ON") == "TECNISA ON"
    assert security_key("ATACADAO S.A ON") == "ATACADAO ON"


def test_registry_failure_means_no_suggestion():
    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    registry = B3Registry(httpx.Client(transport=httpx.MockTransport(failing)))
    assert registry.suggest("FICTICIA ON NM") == []


def test_preview_suggests_and_import_requires_confirmed_tickers(client, app):
    registered = register(client).json()
    portfolio_id = registered["portfolio"]["id"]
    app.state.runtime.suggest_tickers = lambda key: (
        [TickerSuggestion("FICT3", "FICTICIA SA")] if key == "FICTICIA ON" else []
    )
    send = headers(client, BASE)
    document = note_pdf(
        Note(
            [Deal("C", "FICTICIA ON NM", 100, "10.00"), Deal("C", "OUTRA PN N1", 10, "5.00")],
            legacy=True,
            broker_tax_id=BTG,
        )
    )

    preview = client.post("/api/brokerage-notes/preview", headers=send, json={"files": _files(document)}).json()
    assert preview["securities"] == [
        {"specification": "FICTICIA ON", "suggestions": [{"ticker": "FICT3", "name": "FICTICIA SA"}]},
        {"specification": "OUTRA PN", "suggestions": []},
    ]
    # Pending tickers are not note issues: the deals show under the note's name.
    [note] = preview["files"][0]["notes"]
    assert note["issues"] == []
    assert [(m["ticker"], m["specification"]) for m in note["movements"]] == [(None, "FICTICIA ON"), (None, "OUTRA PN")]
    refused = client.post(
        "/api/brokerage-notes", headers=send, json={"files": _files(document), "portfolio_id": portfolio_id}
    )
    assert refused.status_code == 422 and "Confirme o ticker" in refused.json()["detail"]

    choices = {"FICTICIA ON": "fict3", "OUTRA PN": "OTRA4"}
    preview = client.post(
        "/api/brokerage-notes/preview", headers=send, json={"files": _files(document), "ticker_choices": choices}
    ).json()
    assert preview["securities"] == []
    [note] = preview["files"][0]["notes"]
    assert note["issues"] == [] and [m["ticker"] for m in note["movements"]] == ["FICT3", "OTRA4"]

    imported = client.post(
        "/api/brokerage-notes",
        headers=send,
        json={"files": _files(document), "portfolio_id": portfolio_id, "ticker_choices": choices},
    )
    assert imported.status_code == 201, imported.text
    assert sorted(p["ticker"] for p in client.get("/api/positions").json()) == ["FICT3", "OTRA4"]

    invalid = client.post(
        "/api/brokerage-notes/preview",
        headers=send,
        json={"files": _files(document), "ticker_choices": {"FICTICIA ON": "FICTICIA"}},
    )
    assert invalid.status_code == 422


def test_a_confirmed_ticker_is_assumed_on_later_imports(client, app):
    portfolio_id = register(client).json()["portfolio"]["id"]
    app.state.runtime.suggest_tickers = lambda key: []
    send = headers(client, BASE)
    first = note_pdf(Note([Deal("C", "FICTICIA ON NM", 100, "10.00")], legacy=True, broker_tax_id=BTG))
    imported = client.post(
        "/api/brokerage-notes",
        headers=send,
        json={"files": _files(first), "portfolio_id": portfolio_id, "ticker_choices": {"FICTICIA ON": "FICT3"}},
    )
    assert imported.status_code == 201, imported.text

    # Another note, the same security with other markers: nothing to confirm.
    later = note_pdf(
        Note(
            [Deal("V", "FICTICIA ON ED NM", 40, "11.00"), Deal("C", "OUTRA PN N1", 10, "5.00")],
            legacy=True,
            broker_tax_id=BTG,
            number="900002",
            day="11/03/2025",
            settlement="13/03/2025",
        )
    )
    preview = client.post("/api/brokerage-notes/preview", headers=send, json={"files": _files(later)}).json()
    assert [item["specification"] for item in preview["securities"]] == ["OUTRA PN"]
    [note] = preview["files"][0]["notes"]
    assert {m["specification"]: m["ticker"] for m in note["movements"]} == {"FICTICIA ON": "FICT3", "OUTRA PN": None}
    imported = client.post(
        "/api/brokerage-notes",
        headers=send,
        json={"files": _files(later), "portfolio_id": portfolio_id, "ticker_choices": {"OUTRA PN": "OTRA4"}},
    )
    assert imported.status_code == 201, imported.text
    assert {p["ticker"]: p["quantity"] for p in client.get("/api/positions").json()} == {"FICT3": "60", "OTRA4": "10"}


def test_split_before_a_sale_is_fetched_before_asking_about_short_sales(client, app):
    from app.market.quantity_events import refresh_for_import
    from app.models import Instrument
    from app.sources.market_source import MarketEvent

    portfolio_id = register(client).json()["portfolio"]["id"]
    calls = []

    def splits(market, ticker, since):
        calls.append((market, ticker, str(since)))
        return [
            MarketEvent(
                "split:2025-03-20", "split", date(2025, 3, 20), None, None, D("10"), D("1"), {"splitRatio": "10:1"}
            )
        ]

    app.state.runtime.quantity_events = lambda db, instrument_id: refresh_for_import(
        db, db.get(Instrument, instrument_id), yahoo=splits
    )
    send = headers(client, BASE)
    buy = note_pdf(Note([Deal("C", "FUND11 CI", 4, "100.00")], number="800001", broker_tax_id=BTG))
    sale = note_pdf(
        Note(
            [Deal("V", "FUND11 CI", 40, "11.00")],
            number="800002",
            day="25/03/2025",
            settlement="27/03/2025",
            broker_tax_id=BTG,
        )
    )
    imported = client.post(
        "/api/brokerage-notes", headers=send, json={"files": _files(buy, sale), "portfolio_id": portfolio_id}
    )
    assert imported.status_code == 201, imported.text
    assert calls == [("B3", "FUND11", "2025-03-10")]
    assert client.get("/api/positions").json() == []  # 4 units became 40 and were all sold

    # Without a split, the sale still asks for confirmation.
    app.state.runtime.quantity_events = lambda db, instrument_id: refresh_for_import(
        db, db.get(Instrument, instrument_id), yahoo=lambda market, ticker, since: []
    )
    other = note_pdf(Note([Deal("V", "OTHR3 ON", 10, "5.00")], number="800003", broker_tax_id=BTG))
    refused = client.post(
        "/api/brokerage-notes", headers=send, json={"files": _files(other), "portfolio_id": portfolio_id}
    )
    assert refused.status_code == 422 and "OTHR3" in str(refused.json()["detail"])
