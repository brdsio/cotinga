from __future__ import annotations

import base64
import json
from datetime import date
from decimal import Decimal

import httpx
from sqlmodel import Session

from app.market.listed_funds import acronym_of, is_fixed_income_etf, listed_fund, store
from app.models import DailyPrice, Instrument
from app.reports.allocation import indexer_by_name
from app.sources.b3_funds import ListedFund, listed_funds
from tests.conftest import register
from tests.funds.test_funds import headers as fund_headers
from tests.reports.test_income_tax import _setup, _trade


def test_a_code_matches_its_fund_by_the_first_four_characters():
    assert acronym_of("IMAB11") == "IMAB"
    assert acronym_of("5PRE11") == "5PRE"
    assert acronym_of("imab11") == "IMAB"
    assert acronym_of("PETR4") is None
    assert acronym_of("") is None


def test_every_page_of_a_list_is_read():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        params = json.loads(base64.b64decode(request.url.path.rsplit("/", 1)[1]))
        asked.append((params["typeFund"], params["pageNumber"]))
        row = {"acronym": f"AB{params['pageNumber']:02d}", "fundName": "Fundo", "tradingName": " "}
        return httpx.Response(200, json={"page": {"totalPages": 2}, "results": [row]})

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        funds = listed_funds(client, "ETF-RF")
    assert asked == [("ETF-RF", 1), ("ETF-RF", 2)]
    assert [(fund.acronym, fund.trading_name) for fund in funds] == [("AB01", None), ("AB02", None)]


def test_a_fixed_income_etf_is_told_apart(client, app):
    with Session(app.state.database.engine) as db:
        store(
            db,
            [
                ListedFund("BOVA", "ETF", "ISHARES BOVA", None),
                ListedFund("IMAB", "ETF-RF", "IT NOW IMA-B FUNDO DE ÍNDICE", "IT NOW IMAB"),
            ],
        )
        assert listed_fund(db, "IMAB11").fund_type == "ETF-RF"
        assert is_fixed_income_etf(db, "IMAB11", "ETF")
        assert not is_fixed_income_etf(db, "BOVA11", "ETF")
        # Only an ETF: a stock that shares the first characters is not one.
        assert not is_fixed_income_etf(db, "IMAB11", "STOCK")
        # A new download replaces the lists.
        store(db, [ListedFund("BOVA", "ETF", "ISHARES BOVA", None)])
        assert listed_fund(db, "IMAB11") is None


def test_fixed_income_etfs_by_the_index_they_follow():
    assert indexer_by_name("IT NOW IMA-B FUNDO DE ÍNDICE") == ("inflation", False)
    assert indexer_by_name("ETF BRADESCO IMAB5+") == ("inflation", False)
    assert indexer_by_name("BB ETF ÍNDICE DAP5 B3") == ("inflation", False)
    assert indexer_by_name("IT NOW IRFM P3 IT NOW PRE 3") == ("pre", False)
    assert indexer_by_name("INVESTO V8 B3 TESOURO PREFIXADO JUROS") == ("pre", False)
    assert indexer_by_name("TESOURO SELIC FUNDO DE ÍNDICE") == ("post", False)
    assert indexer_by_name("INVESTO TREASURY INVESTO LFTB") == ("post", False)
    assert indexer_by_name("NU IBOXX HIGH YIELD") == ("post", True)


def test_a_fixed_income_etf_stays_out_of_the_darf(client, app):
    user_id, portfolio, (_, _, _, account, _) = _setup(client, app)
    with Session(app.state.database.engine) as db:
        store(db, [ListedFund("IMAB", "ETF-RF", "IT NOW IMA-B FUNDO DE ÍNDICE", None)])
        etf = Instrument(market="B3", ticker="IMAB11", instrument_type="ETF")
        db.add(etf)
        db.commit()
        db.add_all(
            [
                _trade(user_id, portfolio, account, etf.id, "2025-02-03", "buy", "100", "80"),
                _trade(user_id, portfolio, account, etf.id, "2025-03-10", "sell", "40", "90"),
            ]
        )
        db.commit()
        etf_id = etf.id

    report = client.get("/api/taxes", params={"year": 2025, "portfolio_id": portfolio}).json()
    # Taxed at source: no result, sale or tax in the month.
    march = next(month for month in report["months"] if month["month"] == "2025-03-01")
    assert Decimal(march["result"]) == 0 and not march["sales"] and Decimal(march["darf"]) == 0
    (holding,) = report["holdings"]
    assert (holding["code"], holding["code_name"], holding["category"]) == ("07.08", "ETF de renda fixa", "etf_rf")
    assert Decimal(holding["cost"]) == 4800
    # The gain goes to tributação exclusiva; the broker's withholding is not known.
    (income,) = report["incomes"]
    assert (income["instrument_id"], income["kind"], income["withholding"]) == (etf_id, "fixed_income", None)
    assert Decimal(income["gross"]) == 400


def test_the_allocation_counts_a_fixed_income_etf_as_fixed_income(client, app, post_headers):
    register(client)
    portfolio = client.get("/api/portfolio").json()
    send = fund_headers(client, post_headers)
    trade = client.post(
        "/api/listed/movements",
        headers=send,
        json={
            "portfolio_id": portfolio["portfolios"][0]["id"],
            "investment_account_id": portfolio["accounts"][0]["id"],
            "ticker": "IMAB11",
            "trade_date": "2025-02-03",
            "quantity": "10",
            "unit_price": "80.00",
            "fees": "0",
            "submission_id": "77777777-7777-4777-8777-777777777777",
        },
    )
    assert trade.status_code == 201, trade.text
    instrument_id = trade.json()["instrument_id"]
    with Session(app.state.database.engine) as db:
        store(db, [ListedFund("IMAB", "ETF-RF", "IT NOW IMA-B FUNDO DE ÍNDICE", None)])
        instrument = db.get(Instrument, instrument_id)
        instrument.instrument_type = "ETF"
        db.add(instrument)
        db.add(
            DailyPrice(
                instrument_id=instrument_id,
                trading_date=date(2025, 2, 3),
                close=Decimal("81"),
                currency="BRL",
                source="t",
            )
        )
        db.commit()
    (item,) = client.get("/api/allocation").json()["items"]
    assert (item["group"], item["allocation_class"], item["detail"]) == (
        "fixed_income",
        "inflation",
        "ETF de renda fixa",
    )
