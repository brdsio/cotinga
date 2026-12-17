import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import httpx
import pytest
from sqlmodel import Session, select

from app.market.instrument_classification import (
    apply_evidence,
    backfill_classifications,
    classify_from_catalog,
    classify_listed,
    confirm_type,
    identify_instrument,
)
from app.models import Instrument, ListedSecurity, Movement
from app.sources.b3 import B3Client, parse_company
from app.sources.yahoo import YahooSymbolNotFound, parse_chart
from tests.listed.test_investments import headers
from tests.listed.test_trade_corrections import setup_investment

FIXTURES = Path(__file__).parents[1] / "fixtures"
YAHOO = {
    r["ticker"]: r["endpoints"]["chart"]["response"]
    for r in json.loads((FIXTURES / "yahoo-classification-probe.json").read_text(encoding="utf-8"))["instruments"]
}
B3 = json.loads((FIXTURES / "b3-classification-probe.json").read_text(encoding="utf-8"))


def transport(request):
    import base64

    method, encoded = request.url.path.rsplit("/", 2)[-2:]
    params = json.loads(base64.b64decode(encoded))
    row = next((row for row in B3 if row.get("path", "").endswith(f"/{method}/") and row["params"] == params), None)
    # Empty BDR searches are a mocked absence, not fabricated classifications.
    return httpx.Response(200, json=row["response"] if row else {"page": {"totalRecords": 0}, "results": []})


class YahooFixture:
    calls = 0

    def fetch_metadata(self, market, ticker):
        self.calls += 1
        return parse_chart(YAHOO[ticker]).metadata


def listed(db, ticker, bdi, specification, isin, name):
    db.add(
        ListedSecurity(
            market="B3",
            ticker=ticker,
            isin=isin,
            name=name,
            specification=specification,
            bdi=bdi,
            first_trade_date=date(2020, 1, 2),
            last_trade_date=date(2026, 11, 13),
            first_close=D("10"),
            last_close=D("10"),
        )
    )
    db.commit()


# Codes as B3's quotes of 2026 describe them: market (BDI), specification, ISIN, trading name.
@pytest.mark.parametrize(
    "bdi,specification,isin,name,expected",
    [
        ("02", "PN N2", "BRPETRACNPR6", "PETROBRAS", ("STOCK", "b3_quotes")),
        ("02", "UNT N2", "BRALUPCDAM15", "ALUPAR", ("STOCK", "b3_quotes")),
        ("02", "UNT N2", "BRBPACUNT005", "BTGP BANCO", ("STOCK", "b3_quotes")),
        ("35", "UNT", "BRPPLAUNT003", "PPLA", ("BDR", "b3_quotes")),  # A unit traded as a BDR.
        ("34", "DRN", "BRAAPLBDR004", "APPLE", ("BDR", "b3_quotes")),
        ("36", "DRE", "BRACWXBDR003", "MSCI ACWI US", ("BDR_ETF", "b3_quotes")),
        ("12", "CI", "BRHGLGCTF004", "FII CSHG LOG", ("FII", "b3_quotes")),
        ("13", "CI", "BRBBGOCTF000", "FIAGRO BBGO", ("FIAGRO", "b3_quotes")),
        ("14", "CI", "BRAAGRCTF000", "FIAGRO AAGR", ("FIAGRO", "b3_name")),
        ("14", "CI", "BRFTCACTF000", "FI AGRO FYTO", ("FIAGRO", "b3_name")),
        ("14", "CI", "BRBTALCTF000", "FII BTG AGRO", ("FII", "b3_name")),
        ("14", "CI", "BRBDIVCTF000", "FIP BTGDV IE", ("FIP_IE", "b3_name")),
        ("14", "CI", "BRIFRICTF000", "FI ITAU IFRI", ("FI_INFRA", "b3_name")),
        ("14", "CI", "BRBCDICTF000", "INFRA BCDI", ("FI_INFRA", "b3_name")),
        ("14", "CI", "BRBOVACTF003", "ISHARES BOVA", ("ETF", "b3_name")),  # The rest of BDI 14: presumed.
        ("10", "DIR", "BRHYPED01M17", "HYPERA", None),  # Subscription rights.
        ("10", "ON", "BRHYPER01M17", "HYPERA", None),  # A receipt, not the share.
    ],
)
def test_b3_quotes_classify_every_supported_class(bdi, specification, isin, name, expected):
    assert classify_listed(bdi, specification, isin, name) == expected


def test_the_catalog_classifies_and_yahoo_metadata_never_does(client, app):
    with httpx.Client(transport=httpx.MockTransport(transport)) as http, Session(app.state.database.engine) as db:
        listed(db, "HGLG11", "12", "CI", "BRHGLGCTF004", "FII CSHG LOG")
        fund = identify_instrument(db, "HGLG11", yahoo=YahooFixture(), b3=B3Client(http))
        assert (fund.instrument_type, fund.classification_source) == ("FII", "b3_quotes")
        assert fund.yahoo_quote_type == "EQUITY" and json.loads(fund.metadata_json)["b3_history"]["bdi"] == "12"
        # Not in the catalog, and B3's registry lists no fund: Yahoo's fund
        # name ("... Classe de Índice") decides nothing.
        etf = identify_instrument(db, "BOVA11", yahoo=YahooFixture(), b3=B3Client(http))
        assert etf.instrument_type is None and "yahoo" in json.loads(etf.metadata_json)


@pytest.mark.parametrize(
    "ticker,expected", [("PETR4", "STOCK"), ("VALE3", "STOCK"), ("AAPL34", "BDR"), ("MSFT34", "BDR")]
)
def test_a_code_too_new_for_the_quotes_is_classified_by_b3_registry(client, app, ticker, expected):
    with httpx.Client(transport=httpx.MockTransport(transport)) as http, Session(app.state.database.engine) as db:
        instrument = identify_instrument(db, ticker, yahoo=YahooFixture(), b3=B3Client(http))
    assert (instrument.instrument_type, instrument.classification_source) == (expected, "b3") and len(
        instrument.isin
    ) == 12


def test_yahoo_metadata_alone_never_classifies_an_instrument():
    for ticker, metadata in [
        ("UNKNOWN11", {"instrumentType": "EQUITY"}),
        ("BOVA11", {"quoteType": "ETF", "shortName": "Index ETF"}),
        (
            "FUND11",
            {
                "symbol": "FUND11.SA",
                "exchangeName": "SAO",
                "currency": "BRL",
                "longName": "Exemplo Fundo de Investimento Imobiliário",
            },
        ),
    ]:
        instrument = Instrument(market="B3", ticker=ticker)
        apply_evidence(instrument, metadata)
        assert instrument.instrument_type is None and json.loads(instrument.metadata_json)["yahoo"] == metadata


def test_a_presumed_class_never_replaces_a_stronger_source(client, app):
    with Session(app.state.database.engine) as db:
        listed(db, "MIXD11", "14", "CI", "BRMIXDCTF000", "GLPG MIXED")  # BDI 14, no telling name: ETF, presumed.
        cvm = Instrument(market="B3", ticker="MIXD11", instrument_type="FII", classification_source="cvm")
        classify_from_catalog(db, cvm)
        assert (cvm.instrument_type, cvm.classification_source) == ("FII", "cvm")
        legacy = Instrument(
            market="B3", ticker="MIXD11", instrument_type="FII", classification_source="yahoo_fund_name"
        )
        classify_from_catalog(db, legacy)
        assert (legacy.instrument_type, legacy.classification_source) == ("ETF", "b3_name")


def test_manual_and_other_asset_types_survive_refresh_and_conflicts():
    instrument = Instrument(market="B3", ticker="PETR4")
    confirm_type(instrument, "FII", 7)
    confirmed_at = instrument.classification_updated_at
    detail = next(row["response"] for row in B3 if row.get("params", {}).get("codeCVM") == "9512")
    apply_evidence(instrument, {"instrumentType": "EQUITY"}, parse_company("PETR4", detail))
    assert instrument.instrument_type == "FII" and instrument.classification_confirmed_by == 7
    assert json.loads(instrument.metadata_json)["conflicts"]
    confirm_type(instrument, "FII", 8)
    assert instrument.classification_updated_at == confirmed_at and instrument.classification_confirmed_by == 7
    with pytest.raises(ValueError):
        confirm_type(instrument, "STOCK", 8)
    for kind in ["FUND", "FIXED_INCOME"]:
        legacy = Instrument(market="B3", ticker="EXISTING", instrument_type=kind)
        apply_evidence(legacy, {"quoteType": "ETF"})
        assert legacy.instrument_type == kind
    fiagro = Instrument(market="B3", ticker="AAGR11")
    confirm_type(fiagro, "FIAGRO", 7)
    assert fiagro.instrument_type == "FIAGRO"


def test_backfill_is_cached_idempotent_and_never_changes_trades(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers, ticker="PETR4")
    yahoo = YahooFixture()
    with httpx.Client(transport=httpx.MockTransport(transport)) as http:
        with Session(app.state.database.engine) as db:
            before = db.get(Movement, saved["id"]).model_dump_json()
        backfill_classifications(app.state.database, yahoo=yahoo, b3=B3Client(http))
        backfill_classifications(app.state.database, yahoo=yahoo, b3=B3Client(http))
    assert yahoo.calls == 1
    with Session(app.state.database.engine) as db:
        assert len(db.exec(select(Instrument)).all()) == 1
        assert db.get(Movement, saved["id"]).model_dump_json() == before
        assert db.get(Instrument, saved["instrument_id"]).instrument_type == "STOCK"


def test_official_identification_requires_exact_ticker_and_isin():
    detail = next(row["response"] for row in B3 if row.get("params", {}).get("codeCVM") == "9512")
    assert parse_company("PETR4", detail).isin == "BRPETRACNPR6"
    assert parse_company("PETR-DEB62", detail) is None
    assert parse_company("PETR5", detail) is None


def test_unknown_symbol_never_creates_a_catalog_entry(client, app):
    class Missing:
        def fetch_metadata(self, *args):
            raise YahooSymbolNotFound("Not found")

    class Empty:
        def lookup(self, *args):
            return None

    with Session(app.state.database.engine) as db:
        with pytest.raises(YahooSymbolNotFound):
            identify_instrument(db, "XXXX34", yahoo=Missing(), b3=Empty())
        assert db.exec(select(Instrument)).all() == []


def test_trade_registration_and_editing_can_confirm_an_ambiguous_type(client, app, post_headers):
    saved, payload, _ = setup_investment(client, post_headers, ticker="HGLG11")
    response = client.patch(
        f"/api/listed/movements/{saved['id']}",
        headers=headers(client, post_headers),
        json={
            **{key: value for key, value in payload.items() if key != "submission_id"},
            "version": saved["version"],
            "instrument_type": "FII",
        },
    )
    assert response.status_code == 200, response.text
    details = client.get(f"/api/listed/{saved['instrument_id']}").json()
    assert details["instrument_type"] == "FII" and details["classification_source"] == "manual"
    metadata = client.post(
        "/api/instruments/metadata", headers=headers(client, post_headers), json={"ticker": "HGLG11"}
    ).json()
    assert metadata["instrument_type"] == "FII"
    with Session(app.state.database.engine) as db:
        assert db.get(Instrument, saved["instrument_id"]).classification_confirmed_by is not None


def test_conflicting_isin_never_relabels_an_existing_security():
    instrument = Instrument(
        market="B3", ticker="PETR4", isin="BROTHERACN00", instrument_type="FII", classification_source="b3"
    )
    detail = next(row["response"] for row in B3 if row.get("params", {}).get("codeCVM") == "9512")
    apply_evidence(instrument, {}, parse_company("PETR4", detail))
    assert instrument.isin == "BROTHERACN00" and instrument.instrument_type == "FII"
    assert json.loads(instrument.metadata_json)["conflicts"]


@pytest.mark.parametrize(
    "ticker,bdi,name,expected",
    [
        ("HGLG11", "12", "FII CSHG LOG", "FII"),
        ("BOVA11", "14", "ISHARES BOVA", "ETF"),
        ("IFRA11", "14", "FI ITAUINFRA", "FI_INFRA"),
    ],
)
def test_details_classify_from_the_catalog_without_network(client, app, post_headers, ticker, bdi, name, expected):
    saved, _, _ = setup_investment(client, post_headers, ticker=ticker)
    with Session(app.state.database.engine) as db:
        listed(db, ticker, bdi, "CI", f"BR{ticker[:4]}CTF000", name)
    endpoint = f"/api/listed/{saved['instrument_id']}"
    assert client.get(endpoint).json()["instrument_type"] == expected
    with Session(app.state.database.engine) as db:
        assert db.get(Instrument, saved["instrument_id"]).instrument_type == expected


def test_a_manual_correction_survives_what_the_catalog_says(client, app, post_headers):
    saved, payload, _ = setup_investment(client, post_headers, ticker="NOVO11")
    endpoint = f"/api/listed/{saved['instrument_id']}"
    assert client.get(endpoint).json()["instrument_type"] is None
    response = client.patch(
        f"/api/listed/movements/{saved['id']}",
        headers=headers(client, post_headers),
        json={
            **{key: value for key, value in payload.items() if key != "submission_id"},
            "version": saved["version"],
            "instrument_type": "ETF",
        },
    )
    assert response.status_code == 200, response.text
    with Session(app.state.database.engine) as db:
        listed(db, "NOVO11", "12", "CI", "BRNOVOCTF000", "FII NOVO")
    details = client.get(endpoint).json()
    assert details["instrument_type"] == "ETF" and details["classification_source"] == "manual"
    with Session(app.state.database.engine) as db:
        assert json.loads(db.get(Instrument, saved["instrument_id"]).metadata_json)["conflicts"]
