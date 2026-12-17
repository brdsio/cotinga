from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pyarrow as pa
from sqlmodel import Session, select

from app.funds.sync import synchronize_fund
from app.government_bonds.sync import synchronize_bond
from app.market.calendar import B3, NATIONAL
from app.models import BenchmarkQuote, DailyPrice, FundRedemptionTerms
from app.reports.liquidity import add_sessions, bucket_of, first_session
from app.sources.cvm_funds import RedemptionTerms
from app.sources.tesouro_direto import PRICE_SCHEMA
from tests.bank_securities.test_bank_securities import flat_cdi, issuers  # noqa: F401
from tests.conftest import register
from tests.funds.test_funds import EQUITY, FUND, funds, payload  # noqa: F401
from tests.funds.test_funds import headers as fund_headers
from tests.government_bonds.test_government_bonds import EDUCA, sessions
from tests.reports.test_guarantees import apply


def test_buckets_count_business_days_then_calendar_days():
    friday = date(2026, 11, 27)
    assert bucket_of(friday, friday) == "d1"
    # Monday is D+1 of a Friday; Tuesday, D+2.
    assert bucket_of(date(2026, 11, 30), friday) == "d1"
    assert bucket_of(date(2026, 12, 1), friday) == "d5"
    assert bucket_of(friday + timedelta(days=30), friday) == "m1"
    assert bucket_of(friday + timedelta(days=31), friday) == "m3"
    assert bucket_of(friday + timedelta(days=90), friday) == "m3"
    assert bucket_of(friday + timedelta(days=180), friday) == "m6"
    assert bucket_of(friday + timedelta(days=181), friday) == "y1"
    assert bucket_of(date(2027, 11, 27), friday) == "y1"
    assert bucket_of(date(2027, 11, 28), friday) == "y5"
    assert bucket_of(date(2031, 11, 27), friday) == "y5"
    assert bucket_of(date(2031, 11, 28), friday) == "later"
    # 29/02 has no twin out of a leap year: 28/02.
    assert bucket_of(date(2029, 2, 28), date(2028, 2, 29)) == "y1"
    assert bucket_of(None, friday) == "unknown"
    # A request on a Saturday counts from Monday.
    assert first_session(B3, date(2026, 11, 28)) == date(2026, 11, 30)
    # B3 closes on Christmas Eve: a sale on 23/12 settles on 29/12.
    assert add_sessions(B3, date(2026, 12, 23), 2) == date(2026, 12, 29)


def test_funds_stocks_and_bank_titles(client, app, post_headers, funds, issuers):  # noqa: F811
    app.state.runtime.bank_issuers = issuers
    funds.data.store_redemption_terms({FUND: RedemptionTerms(0, 1, True, date(2026, 3, 1))})
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = fund_headers(client, post_headers)
    fixed = client.post("/api/funds/movements", headers=send, json=payload(portfolio, account)).json()
    equity = client.post(
        "/api/funds/movements",
        headers=send,
        json=payload(portfolio, account, fund_key=EQUITY, submission_id="22222222-2222-4222-8222-222222222222"),
    ).json()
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
    daily = apply(client, send, portfolio, account, 7, amount="5000.00", daily_liquidity=True)
    locked = apply(client, send, portfolio, account, 8, amount="8000.00")

    today = date.today()
    report = client.get("/api/liquidity").json()
    assert report["portfolio_id"] is None and report["as_of"] == today.isoformat()
    items = {item["instrument_id"]: item for item in report["items"]}

    cvm = items[fixed["instrument_id"]]
    assert (cvm["rule"], cvm["days"], cvm["business_days"], cvm["terms_source"]) == ("settlement", 1, True, "cvm")
    assert cvm["available_on"] == add_sessions(NATIONAL, first_session(NATIONAL, today), 1).isoformat()
    assert cvm["bucket"] == "d1"
    # Without CVM's terms, the investor is asked for them.
    missing = items[equity["instrument_id"]]
    assert (missing["rule"], missing["available_on"], missing["bucket"]) == ("missing_terms", None, "unknown")

    shares = items[stock["instrument_id"]]
    assert (shares["rule"], shares["days"], Decimal(shares["value"])) == ("settlement", 2, 310)
    assert shares["available_on"] == add_sessions(B3, first_session(B3, today), 2).isoformat()

    assert (items[daily]["rule"], items[daily]["days"], items[daily]["bucket"]) == ("daily", 0, "d1")
    assert (items[locked]["rule"], items[locked]["available_on"]) == ("maturity", "2030-01-02")
    assert items[locked]["bucket"] == "y5"

    # Sorted by when the money comes; the unknown last.
    days = [item["available_on"] for item in report["items"]]
    assert days[-1] is None and days[:-1] == sorted(days[:-1])
    buckets = {bucket["key"]: Decimal(bucket["value"]) for bucket in report["buckets"]}
    assert list(buckets) == ["d1", "d5", "m1", "m3", "m6", "y1", "y5", "later", "closed", "unknown"]
    assert sum(buckets.values()) == Decimal(report["total"])
    assert buckets["unknown"] == Decimal(missing["value"])

    # Typed terms: D+32 calendar days, paid on a business day.
    url = f"/api/funds/{equity['instrument_id']}/redemption-terms"
    client.put(url, headers=send, json={"conversion_days": 30, "payment_days": 32, "business_days": False})
    typed = next(
        item
        for item in client.get("/api/liquidity", params={"portfolio_id": portfolio}).json()["items"]
        if item["instrument_id"] == equity["instrument_id"]
    )
    paid = first_session(NATIONAL, first_session(NATIONAL, today) + timedelta(days=32))
    assert (typed["rule"], typed["terms_source"], typed["business_days"]) == ("settlement", "user", False)
    assert (typed["conversion_days"], typed["days"], typed["available_on"]) == (30, 32, paid.isoformat())

    def closed_fund(**terms):
        saved = client.put(url, headers=send, json={"closed": True} | terms)
        assert saved.status_code == 200, saved.text
        report = client.get("/api/liquidity").json()
        item = next(item for item in report["items"] if item["instrument_id"] == equity["instrument_id"])
        buckets = {bucket["key"]: Decimal(bucket["value"]) for bucket in report["buckets"]}
        return item, buckets

    # A closed fund pays when it ends; without a date, it is known to have none.
    item, buckets = closed_fund()
    assert (item["rule"], item["available_on"], item["bucket"]) == ("closed", None, "closed")
    assert buckets["closed"] == Decimal(item["value"]) and buckets["unknown"] == 0
    end = today + timedelta(days=800)
    item, buckets = closed_fund(closes_on=end.isoformat())
    assert (item["closes_on"], item["available_on"]) == (end.isoformat(), first_session(NATIONAL, end).isoformat())
    assert item["bucket"] == "y5" and buckets["closed"] == 0
    # The end typed has gone by and the fund is still there: no date again.
    with Session(app.state.database.engine) as db:
        row = db.exec(select(FundRedemptionTerms)).one()
        row.closes_on = today - timedelta(days=1)
        db.add(row)
        db.commit()
    late = next(item for item in client.get("/api/liquidity").json()["items"] if item["rule"] == "closed")
    assert (late["available_on"], late["bucket"]) == (None, "closed")

    assert client.get("/api/liquidity", params={"portfolio_id": 9999}).status_code == 404


def test_educa_lots_in_lockup_apart(client, app, post_headers):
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
    old, recent = days[10], days[-5]
    for n, (day, quantity) in enumerate(((old, "1"), (recent, "3"))):
        created = client.post(
            "/api/government-bonds/movements",
            headers=send,
            json={
                "portfolio_id": portfolio,
                "investment_account_id": account,
                "code": "EDUCA-20341215",
                "movement_type": "purchase",
                "movement_date": day.isoformat(),
                "unit_price": "3010.00",
                "quantity": quantity,
                "submission_id": f"{n:08d}-3333-4333-8333-333333333333",
            },
        )
        assert created.status_code == 201, created.text
    assert synchronize_bond(app.state.database, created.json()["instrument_id"], data, download=False)

    items = client.get("/api/liquidity").json()["items"]
    assert [(item["rule"], Decimal(item["value"])) for item in items] == [("settlement", 3000), ("lockup", 9000)]
    free, lockup = items
    assert free["available_on"] == add_sessions(B3, first_session(B3, today), 1).isoformat()
    unlocks = recent + timedelta(days=60)
    assert lockup["unlocks_on"] == unlocks.isoformat()
    assert lockup["available_on"] == add_sessions(B3, first_session(B3, unlocks), 1).isoformat()
    assert lockup["bucket"] == "m3"
