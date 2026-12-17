import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from sqlmodel import Session, select

from app.market.data import synchronize_instrument
from app.models import CorporateAction, DailyPrice, Instrument, MarketDataSync, Movement
from app.security import CSRF_COOKIE_NAME
from app.sources.market_source import MarketEvent, MarketPrice, MarketSeries
from app.sources.yahoo import YahooError, parse_chart
from tests.conftest import register


def headers(client, base):
    return {**base, "X-CSRF-Token": client.cookies.get(CSRF_COOKIE_NAME)}


def test_database_keeps_connections_alive_across_worker_threads(app, client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(8)

    def read():
        with app.state.database.session() as db:
            db.connection().exec_driver_sql("SELECT 1").scalar_one()
            barrier.wait(timeout=10)
            return db.connection().exec_driver_sql("SELECT 1").scalar_one()

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(lambda _: read(), range(8))) == [1] * 8


def test_repeated_quote_sync_handles_persisted_timezone(client, app, post_headers):
    from app.models import CurrentQuote

    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json=trade_payload(portfolio["id"], account["id"], "11111111-1111-4111-8111-111111111111"),
    )
    with Session(app.state.database.engine) as db:
        instrument_id = db.exec(select(Instrument.id)).one()

    class Quotes:
        timestamp = datetime.fromisoformat("2025-01-20T14:00:00-03:00")
        price = Decimal("30")

        def fetch(self, *args):
            return MarketSeries("BRL", "America/Sao_Paulo", (), (), self.price, self.timestamp)

    quotes = Quotes()
    for price in ("30", "31"):
        quotes.price = Decimal(price)
        assert synchronize_instrument(app.state.database, instrument_id, client=quotes)
    quotes.timestamp = datetime.fromisoformat("2025-01-20T16:59:00+00:00")
    quotes.price = Decimal("1")
    assert synchronize_instrument(app.state.database, instrument_id, client=quotes)
    with Session(app.state.database.engine) as db:
        assert db.exec(select(CurrentQuote)).one().price == Decimal("31")
        assert db.exec(select(MarketDataSync)).one().status == "ready"


def trade_payload(portfolio_id, account_id, submission_id, quantity="10", trade_date="2025-01-02"):
    return {
        "portfolio_id": portfolio_id,
        "investment_account_id": account_id,
        "ticker": "petr4",
        "trade_date": trade_date,
        "quantity": quantity,
        "unit_price": "30.00",
        "fees": "1.50",
        "submission_id": submission_id,
    }


def test_an_imported_price_with_ten_places_can_be_saved_again(client, post_headers):
    # The note import stores the average of its lines with ten places; editing
    # that trade sends the price back as it is.
    portfolio = register(client).json()["portfolio"]
    accounts = client.get("/api/portfolio").json()["accounts"]
    payload = {**trade_payload(portfolio["id"], accounts[0]["id"], str(uuid4())), "unit_price": "89.6500239234"}
    saved = client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    assert saved.status_code == 201, saved.text
    assert Decimal(saved.json()["unit_price"]) == Decimal("89.6500239234")
    too_precise = {**payload, "submission_id": str(uuid4()), "unit_price": "89.65002392341"}
    assert (
        client.post("/api/listed/movements", headers=headers(client, post_headers), json=too_precise).status_code == 422
    )


def test_trade_is_idempotent_but_identical_trades_with_new_keys_are_valid(client, app, post_headers):
    portfolio = register(client).json()["portfolio"]
    accounts = client.get("/api/portfolio").json()["accounts"]
    payload = trade_payload(portfolio["id"], accounts[0]["id"], "11111111-1111-4111-8111-111111111111")
    first = client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    repeated = client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    payload["submission_id"] = "22222222-2222-4222-8222-222222222222"
    second = client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    assert (first.status_code, repeated.status_code, second.status_code) == (201, 200, 201)
    assert Decimal(first.json()["gross_value"]) == Decimal("300")
    assert Decimal(first.json()["total_disbursement"]) == Decimal("301.5")
    with Session(app.state.database.engine) as db:
        assert len(db.exec(select(Movement)).all()) == 2
        assert len(db.exec(select(Instrument)).all()) == 1


def test_positions_consolidate_accounts_and_portfolios(client, app, post_headers):
    principal = register(client).json()["portfolio"]
    other = client.post("/api/portfolios", headers=headers(client, post_headers), json={"name": "Outro"}).json()
    accounts = client.get("/api/portfolio").json()["accounts"]
    payloads = [
        trade_payload(principal["id"], accounts[0]["id"], "11111111-1111-4111-8111-111111111111", "10"),
        trade_payload(principal["id"], accounts[1]["id"], "22222222-2222-4222-8222-222222222222", "5"),
        trade_payload(other["id"], accounts[0]["id"], "33333333-3333-4333-8333-333333333333", "2"),
    ]
    for payload in payloads:
        assert (
            client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload).status_code == 201
        )
    assert Decimal(client.get(f"/api/positions?portfolio_id={principal['id']}").json()[0]["quantity"]) == 15
    assert Decimal(client.get(f"/api/positions?portfolio_id={other['id']}").json()[0]["quantity"]) == 2
    assert Decimal(client.get("/api/positions").json()[0]["quantity"]) == 17


def test_distribution_eligibility_excludes_ex_date_and_retroactive_trade_recalculates(client, app, post_headers):
    principal = register(client).json()["portfolio"]
    other = client.post("/api/portfolios", headers=headers(client, post_headers), json={"name": "Outro"}).json()
    account = client.get("/api/portfolio").json()["accounts"][0]
    rows = [(principal, "10", "2025-01-02"), (principal, "5", "2025-01-10"), (other, "2", "2025-01-02")]
    for index, (portfolio, quantity, day) in enumerate(rows, 1):
        payload = trade_payload(
            portfolio["id"], account["id"], f"{index:08d}-1111-4111-8111-111111111111", quantity, day
        )
        client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    with Session(app.state.database.engine) as db:
        instrument = db.exec(select(Instrument)).one()
        db.add(
            CorporateAction(
                instrument_id=instrument.id,
                event_type="cash_distribution",
                source="yahoo",
                source_event_id="dividend:fixture",
                ex_date=date(2025, 1, 10),
                amount_per_share=Decimal("0.375"),
                currency="BRL",
                raw_data="{}",
            )
        )
        db.commit()
        instrument_id = instrument.id
    details = client.get(f"/api/listed/{instrument_id}").json()
    events = [event for event in details["history"]["events"] if event.get("action_id")]
    assert {event["portfolio_id"]: Decimal(event["calculated_gross_amount"]) for event in events} == {
        principal["id"]: Decimal("3.75"),
        other["id"]: Decimal("0.75"),
    }
    assert Decimal(details["history"]["summary"]["distributions_accounted"]) == Decimal("4.50")
    assert "/api/entitlements" not in client.app.openapi()["paths"]
    retro = trade_payload(principal["id"], account["id"], "44444444-4444-4444-8444-444444444444", "4", "2025-01-03")
    client.post("/api/listed/movements", headers=headers(client, post_headers), json=retro)
    details = client.get(f"/api/listed/{instrument_id}").json()
    events = [event for event in details["history"]["events"] if event.get("action_id")]
    values = {event["portfolio_id"]: Decimal(event["calculated_gross_amount"]) for event in events}
    assert values[principal["id"]] == Decimal("5.25")
    assert Decimal(details["history"]["summary"]["distributions_accounted"]) == Decimal("6.00")


def test_real_fixture_keeps_index_alignment_and_event_independent_of_null_bar():
    payload = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "yahoo_petr4_2025_04.json").read_text(encoding="utf-8")
    )
    chart = parse_chart(payload, now=datetime.fromisoformat("2025-04-22T12:00:00-03:00"))
    assert [x.trading_date.isoformat() for x in chart.prices] == ["2025-04-14", "2025-04-16", "2025-04-17"]
    assert chart.events[0].event_date == date(2025, 4, 17)
    assert chart.events[0].amount_per_share == Decimal("0.74813")


def test_reprocessing_corrects_event_without_duplicates_and_recovers_failure(client, app, post_headers):
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json=trade_payload(portfolio["id"], account["id"], "11111111-1111-4111-8111-111111111111"),
    )
    with Session(app.state.database.engine) as db:
        instrument_id = db.exec(select(Instrument.id)).one()

    class Failing:
        def fetch(self, *args):
            raise YahooError("temporário")

    assert not synchronize_instrument(
        app.state.database, instrument_id, date(2025, 1, 1), date(2025, 1, 20), client=Failing()
    )
    with Session(app.state.database.engine) as db:
        assert db.exec(select(MarketDataSync)).one().status == "error"

    class FixtureClient:
        amount = Decimal("0.375")

        def fetch(self, *args):
            return MarketSeries(
                "BRL",
                "America/Sao_Paulo",
                (MarketPrice(date(2025, 1, 9), Decimal("30.10")),),
                (
                    MarketEvent(
                        "dividend:fixed",
                        "cash_distribution",
                        date(2025, 1, 10),
                        self.amount,
                        "BRL",
                        None,
                        None,
                        {"amount": str(self.amount)},
                    ),
                ),
            )

    fixture = FixtureClient()
    assert synchronize_instrument(
        app.state.database, instrument_id, date(2025, 1, 1), date(2025, 1, 20), client=fixture
    )
    fixture.amount = Decimal("0.4001")
    assert synchronize_instrument(
        app.state.database, instrument_id, date(2025, 1, 1), date(2025, 1, 20), client=fixture
    )
    with Session(app.state.database.engine) as db:
        assert len(db.exec(select(DailyPrice)).all()) == 1
        actions = db.exec(select(CorporateAction)).all()
        assert len(actions) == 1 and actions[0].amount_per_share == Decimal("0.4001")
        assert db.exec(select(MarketDataSync)).one().status == "ready"

    class NoEvents:
        def fetch(self, *args):
            return MarketSeries("BRL", "America/Sao_Paulo", (), ())

    assert synchronize_instrument(
        app.state.database, instrument_id, date(2024, 12, 1), date(2024, 12, 31), client=NoEvents()
    )
    with Session(app.state.database.engine) as db:
        sync = db.exec(select(MarketDataSync)).one()
        assert sync.covered_from == date(2024, 12, 1)
        assert len(db.exec(select(CorporateAction)).all()) == 1


def test_split_ratio_uses_new_shares_over_old_shares(client, app, post_headers):
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json=trade_payload(portfolio["id"], account["id"], "11111111-1111-4111-8111-111111111111", "10", "2025-01-02"),
    )
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json=trade_payload(portfolio["id"], account["id"], "22222222-2222-4222-8222-222222222222", "5", "2025-01-10"),
    )
    with Session(app.state.database.engine) as db:
        instrument = db.exec(select(Instrument)).one()
        db.add(
            CorporateAction(
                instrument_id=instrument.id,
                event_type="split",
                source="yahoo",
                source_event_id="split:fixture",
                effective_date=date(2025, 1, 10),
                ratio_numerator=Decimal("2"),
                ratio_denominator=Decimal("1"),
                raw_data="{}",
            )
        )
        db.commit()
    # Ten old shares become twenty; five bought on the effective date are already
    # on the new basis and must not be multiplied again.
    assert Decimal(client.get("/api/positions").json()[0]["quantity"]) == 25


def test_sync_range_cannot_reach_past_today(client, post_headers):
    from datetime import timedelta

    from tests.listed.test_trade_corrections import setup_investment

    saved, _, _ = setup_investment(client, post_headers)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    for query in (f"end={tomorrow}", f"start={tomorrow}", "end=9999-12-30"):
        response = client.post(
            f"/api/instruments/{saved['instrument_id']}/sync?{query}", headers=headers(client, post_headers)
        )
        assert response.status_code == 422, query


def test_yahoo_32_bit_quotes_keep_their_intended_decimals():
    from app.sources.yahoo import quote_number

    # Yahoo sends quotes as 32-bit floats; the noise is not part of the price.
    assert quote_number(17.360000610351562) == Decimal("17.36")
    assert quote_number(2298.989990234375) == Decimal("2298.99")
    # A value that is not a 32-bit float is kept as sent.
    assert quote_number(17.36) == Decimal("17.36") and quote_number(0.0948291240) == Decimal("0.094829124")
