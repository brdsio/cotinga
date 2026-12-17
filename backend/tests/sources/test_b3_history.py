from __future__ import annotations

import base64
import json
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, select

from app.config import Settings
from app.database import Database
from app.market.data import synchronize_instrument, verify_trades
from app.market.listed_securities import check_traded, ensure_catalog, ticker_chain
from app.models import DailyPrice, Instrument, ListedSecurity, MarketDataSync, Movement
from app.sources.b3_history import B3History, parse_line
from app.sources.market_source import MarketEvent, MarketPrice, MarketSeries
from app.sources.yahoo import YahooSymbolNotFound
from tests.conftest import ORIGIN, register
from tests.cotahist_factory import FakeB3, Quote, every_weekday, line
from tests.listed.test_investments import headers, trade_payload
from tests.sinacor_factory import Deal, Note, note_pdf

SP = ZoneInfo("America/Sao_Paulo")


def clock(value: datetime):
    return lambda: value


@pytest.fixture
def database(settings: Settings):
    db = Database(settings)
    db.initialize()
    yield db
    db.dispose()


def test_reads_only_the_spot_market_in_the_units_of_the_day():
    quote = Quote(date(2021, 3, 1), "FICT3", "12.34", low="12.00", high="12.50")
    row = parse_line(line(quote).encode("latin-1"))
    assert row["ticker"] == "FICT3" and row["trading_date"] == date(2021, 3, 1)
    assert (row["close"], row["low"], row["high"], row["quote_factor"]) == (1234, 1200, 1250, 1)
    assert row["specification"] == "ON NM" and row["distribution"] == 100
    # Options carry the underlying ISIN; odd lots repeat the code: both excluded.
    assert parse_line(line(Quote(date(2021, 3, 1), "FICTC120", "1.00", market="070")).encode("latin-1")) is None
    assert parse_line(line(Quote(date(2021, 3, 1), "FICT3F", "12.34", bdi="96")).encode("latin-1")) is None


def test_closed_years_download_once_and_the_current_year_after_each_publication(tmp_path):
    b3 = FakeB3({2021: [Quote(date(2021, 12, 30), "FICT3", "10")], 2026: [Quote(date(2026, 11, 10), "FICT3", "11")]})
    now = datetime(2026, 11, 11, 10, 0, tzinfo=SP)
    history = B3History(tmp_path, client=b3.client(), now=lambda: now)
    assert history.ensure_year(2021) and history.ensure_year(2021)
    assert b3.downloads[2021] == 1 and history.through(2021) == date(2021, 12, 30)
    assert not history.ensure_year(2019)  # B3 has no file: unavailable, not an error
    assert history.ensure_year(2026) and b3.downloads[2026] == 1
    # Before the evening publication, the morning file is current.
    now = datetime(2026, 11, 11, 20, 0, tzinfo=SP)
    assert history.ensure_year(2026) and b3.downloads[2026] == 1
    # After it, one rebuild; no new sessions yet: no retry loop for three hours.
    now = datetime(2026, 11, 11, 21, 30, tzinfo=SP)
    history.ensure_year(2026)
    history.ensure_year(2026)
    assert b3.downloads[2026] == 2
    b3.years[2026].append(Quote(date(2026, 11, 11), "FICT3", "12"))
    now = datetime(2026, 11, 12, 1, 0, tzinfo=SP)
    history.ensure_year(2026)
    assert b3.downloads[2026] == 3 and history.through(2026) == date(2026, 11, 11)
    [session] = history.sessions(["FICT3"], date(2026, 11, 11), date(2026, 11, 11))
    assert session.close == D("12")


def test_prices_keep_exact_decimals_and_quote_factors(tmp_path):
    b3 = FakeB3({2020: [Quote(date(2020, 1, 2), "FICT3", "1234.56", factor=1000)]})
    history = B3History(tmp_path, client=b3.client(), now=clock(datetime(2026, 1, 5, tzinfo=SP)))
    session = history.session(["FICT3"], date(2020, 1, 2))
    assert session.close == D("1.23456")


def ticker_change_years():
    days = [date(2025, 10, 29), date(2025, 10, 30), date(2025, 10, 31), date(2025, 11, 3), date(2025, 11, 4)]
    old = [
        Quote(day, "FICR3", close, isin="BRFICRACNOR0")
        for day, close in zip(days[:3], ("86.10", "86.40", "86.99"), strict=False)
    ]
    new = [
        Quote(day, "FICJ3", close, isin="BRFICJACNOR1")
        for day, close in zip(days[3:], ("87.27", "87.50"), strict=False)
    ]
    # A merger on the same day: same name, but a discontinuous price.
    merged = [
        Quote(days[2], "MERG3", "21.12", name="MESCLA", isin="BRMERGACNOR0"),
        Quote(days[3], "MERN3", "15.00", name="MESCLA", isin="BRMERNACNOR0"),
    ]
    # The segment changed and so did the code, but not the security.
    segment = [
        Quote(days[2], "FUND11B", "609.99", name="FII FICTICIO", specification="CI", bdi="12", isin="BRFUNDCTF000"),
        Quote(days[3], "FUND11", "596.04", name="FII FICTICIO", specification="CI ATZ", bdi="12", isin="BRFUNDCTF000"),
    ]
    # Still traded on the last session: a code that did not stop.
    other = [Quote(day, "OUTR4", "5", name="OUTRA", specification="PN N1", isin="BROUTRACNPR0") for day in days]
    return {2025: old + new + merged + segment + other}


def test_infers_ticker_changes_only_for_continuous_securities(tmp_path, database):
    history = B3History(
        tmp_path, client=FakeB3(ticker_change_years()).client(), now=clock(datetime(2026, 1, 5, tzinfo=SP))
    )
    with database.session() as db:
        assert ensure_catalog(db, history, {2025})
        rows = {row.ticker: row for row in db.exec(select(ListedSecurity)).all()}
        assert (rows["FICR3"].successor_ticker, rows["FICR3"].successor_basis) == ("FICJ3", "inferred")
        assert (rows["FUND11B"].successor_ticker, rows["FUND11B"].successor_basis) == ("FUND11", "same_isin")
        assert rows["MERG3"].successor_ticker is None
        assert rows["OUTR4"].successor_ticker is None
        assert rows["FICR3"].first_trade_date == date(2025, 10, 29) and rows["FICR3"].last_close == D("86.99")
        assert [row.ticker for row in ticker_chain(db, "FICJ3")] == ["FICR3", "FICJ3"]
        assert [row.ticker for row in ticker_chain(db, "FICR3")] == ["FICR3", "FICJ3"]


def test_refuses_trades_on_days_the_security_was_not_traded(tmp_path, database):
    years = ticker_change_years()
    years[2026] = [Quote(date(2026, 1, 2), "FICJ3", "88", isin="BRFICJACNOR1")]
    history = B3History(tmp_path, client=FakeB3(years).client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP)))
    with database.session() as db:
        # The new code covers the old code's sessions: same security.
        check_traded(db, history, "FICJ3", date(2025, 10, 30))
        check_traded(db, history, "FICR3", date(2026, 1, 2))
        with pytest.raises(
            ValueError, match="MERG3 não era mais negociado na B3 em 03/11/2025: o último pregão foi em 31/10/2025"
        ):
            check_traded(db, history, "MERG3", date(2025, 11, 3))
        with pytest.raises(ValueError, match="MERN3 ainda não era negociado na B3 em 31/10/2025"):
            check_traded(db, history, "MERN3", date(2025, 10, 31))
        with pytest.raises(ValueError, match="NADA3 não teve negócios na B3 em 2025"):
            check_traded(db, history, "NADA3", date(2025, 10, 31))
        # Without official data for the year, the trade is not refused.
        check_traded(db, history, "NADA3", date(2019, 5, 2))


# --- Through the API and the market data sync ---------------------------------

BASE = {"Origin": ORIGIN, "Content-Type": "application/json"}


def api_years():
    years = ticker_change_years()
    years[2025] += [Quote(date(2025, 3, 10), "FICR3", "15.99", isin="BRFICRACNOR0", low="15.80", high="16.27")]
    years[2025] += every_weekday(2025, closed={date(2025, 11, 20)})
    return years


def cached(app, *years):
    """B3's years already fetched, through today (as after the warm-up)."""
    from app.market.listed_securities import years_since

    with Session(app.state.database.engine) as db:
        ensure_catalog(
            db, app.state.runtime.b3_history, set(years) | set(years_since(app.state.runtime.b3_history, min(years)))
        )


def test_api_refuses_a_trade_on_a_day_the_code_did_not_trade(client, app, tmp_path):
    app.state.runtime.b3_history = B3History(
        tmp_path / "b3", client=FakeB3(api_years()).client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    )
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    send = headers(client, BASE)
    cached(app, 2025)
    payload = {
        **trade_payload(portfolio["id"], account["id"], str(uuid4()), trade_date="2025-11-04"),
        "ticker": "MERG3",
    }
    refused = client.post("/api/listed/movements", headers=send, json=payload)
    assert refused.status_code == 422
    assert "MERG3 não era mais negociado na B3 em 04/11/2025: o último pregão foi em 31/10/2025" in refused.text
    holiday = client.post(
        "/api/listed/movements", headers=send, json={**payload, "ticker": "FICJ3", "trade_date": "2025-11-20"}
    )
    assert holiday.status_code == 422 and "Não houve pregão na B3 em 20/11/2025 (quinta-feira)" in holiday.text
    # The current code of the same security, on a day of the former code.
    created = client.post(
        "/api/listed/movements", headers=send, json={**payload, "ticker": "FICJ3", "trade_date": "2025-10-30"}
    )
    assert created.status_code == 201, created.text
    assert created.json()["market_check"] == "ok"


def test_a_trade_is_saved_at_once_and_checked_when_the_year_arrives(client, app, tmp_path):
    b3 = FakeB3(api_years())
    app.state.runtime.b3_history = B3History(
        tmp_path / "b3", client=b3.client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    )
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    send = headers(client, BASE)
    payload = {
        **trade_payload(portfolio["id"], account["id"], str(uuid4()), trade_date="2025-11-04"),
        "ticker": "MERG3",
    }
    saved = client.post("/api/listed/movements", headers=send, json=payload)
    assert saved.status_code == 201 and saved.json()["market_check"] is None
    status = client.get("/api/market-data/status").json()
    assert status[0]["trades_checking"] == 1
    # The sync fetches the years through today and checks the trade.
    cached(app, 2025)
    with Session(app.state.database.engine) as db:
        verify_trades(db, app.state.runtime.b3_history, db.get(Instrument, saved.json()["instrument_id"]))
        db.commit()
    status = client.get("/api/market-data/status").json()
    assert status[0]["trades_checking"] == 0
    assert status[0]["trades_failed"] == [
        {
            "id": saved.json()["id"],
            "trade_date": "2025-11-04",
            "message": "MERG3 não era mais negociado na B3 em 04/11/2025: o último pregão foi em 31/10/2025.",
        }
    ]


def test_a_trade_on_a_day_without_session_is_flagged_with_the_reason_only(client, app, tmp_path):
    app.state.runtime.b3_history = B3History(
        tmp_path / "b3", client=FakeB3(api_years()).client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    )
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    payload = {
        **trade_payload(portfolio["id"], account["id"], str(uuid4()), trade_date="2025-11-20"),
        "ticker": "FICJ3",
    }
    saved = client.post("/api/listed/movements", headers=headers(client, BASE), json=payload)
    assert saved.status_code == 201 and saved.json()["market_check"] is None  # B3's year not here yet.
    cached(app, 2025)
    with Session(app.state.database.engine) as db:
        verify_trades(db, app.state.runtime.b3_history, db.get(Instrument, saved.json()["instrument_id"]))
        db.commit()
    [failed] = client.get("/api/market-data/status").json()[0]["trades_failed"]
    # The notice links to the trade: no "Confira a data da operação" before the link.
    assert failed["message"] == "Não houve pregão na B3 em 20/11/2025 (quinta-feira)."


def test_times_are_stored_in_utc_and_read_back_with_their_zone():

    from app.models import UtcDateTime
    from app.schemas import MarketDataStatusResponse

    column = UtcDateTime()
    # SQLite keeps no zone: 14:47 in São Paulo goes in as 17:47 UTC...
    stored = column.process_bind_param(datetime(2026, 11, 19, 14, 47, tzinfo=SP), None)
    assert stored == datetime(2026, 11, 19, 17, 47)
    # ...and comes back as that instant, which the API sends with its zone.
    read = column.process_result_value(stored, None)
    assert read == datetime(2026, 11, 19, 17, 47, tzinfo=UTC)
    status = MarketDataStatusResponse(instrument_id=1, ticker="FICT4", status="ready", last_success_at=read)
    assert status.model_dump(mode="json")["last_success_at"] == "2026-11-19T17:47:00Z"
    # A time without a zone could be either: it is refused.
    with pytest.raises(ValueError):
        column.process_bind_param(datetime(2026, 11, 19, 14, 47), None)


def test_the_calendar_closes_weekends_holidays_and_days_without_session(client, app, tmp_path):
    app.state.runtime.b3_history = B3History(
        tmp_path / "b3", client=FakeB3(api_years()).client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    )
    register(client)
    rules = client.get("/api/market-calendar", params={"year": 2024}).json()
    assert rules["source"] == "rules"
    assert {"2024-02-12", "2024-02-13", "2024-03-29", "2024-05-30", "2024-11-20", "2024-12-31"} <= set(rules["closed"])
    cached(app, 2025)
    official = client.get("/api/market-calendar", params={"year": 2025}).json()
    assert official["source"] == "b3" and official["closed"] == ["2025-11-20"]
    # Banks and CETIP settle on the year's last day and on Christmas Eve.
    national = client.get("/api/market-calendar", params={"year": 2025, "market": "ANBIMA"}).json()
    assert national["source"] == "rules"
    assert "2025-12-31" not in national["closed"] and "2025-12-24" not in national["closed"]
    assert {"2025-03-03", "2025-11-20", "2025-12-25"} <= set(national["closed"])


def test_suggests_the_close_of_a_past_session_in_that_day_units(client, app, tmp_path):
    app.state.runtime.b3_history = B3History(
        tmp_path / "b3", client=FakeB3(api_years()).client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    )
    register(client)
    cached(app, 2025)
    session = client.get("/api/instruments/session", params={"ticker": "ficj3", "date": "2025-03-10"})
    assert session.status_code == 200, session.text
    body = session.json()
    assert (body["ticker"], body["traded_ticker"], body["trading_date"]) == ("FICJ3", "FICR3", "2025-03-10")
    assert (D(body["close"]), D(body["low"]), D(body["high"]), body["suggested_unit_price"]) == (
        D("15.99"),
        D("15.80"),
        D("16.27"),
        "15.99",
    )
    missing = client.get("/api/instruments/session", params={"ticker": "FICJ3", "date": "2025-03-08"})
    assert missing.status_code == 404 and "FICJ3 não teve negócios na B3 em 08/03/2025" in missing.text


def test_ticker_check_never_waits_for_a_year_and_knows_it_once_fetched(client, app, tmp_path):
    # A fresh install caches nothing: a code delisted years ago is accepted
    # while its year is fetched, and known on its own dates afterwards.
    years = {
        2024: [
            Quote(date(2024, 5, 10), "OLDX3", "10", name="OLDX", isin="BROLDXACNOR0"),
            Quote(date(2024, 6, 28), "OLDX3", "11", name="OLDX", isin="BROLDXACNOR0"),
            *every_weekday(2024),
        ],
        2026: [Quote(date(2026, 1, 2), "FICT3", "5"), Quote(date(2026, 1, 5), "FICT3", "5")],
    }
    b3 = FakeB3(years)
    app.state.runtime.b3_history = B3History(
        tmp_path / "b3", client=b3.client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    )
    register(client)
    send = headers(client, BASE)
    pending = client.post(
        "/api/instruments/metadata", headers=send, json={"ticker": "oldx3", "trade_date": "2024-05-20"}
    )
    assert pending.status_code == 200, pending.text
    cached(app, 2024, 2026)
    today = client.post("/api/instruments/metadata", headers=send, json={"ticker": "OLDX3", "trade_date": "2026-01-05"})
    assert (
        today.status_code == 404
        and "OLDX3 não era mais negociado na B3 em 05/01/2026: o último pregão foi em 28/06/2024" in today.text
    )
    past = client.post("/api/instruments/metadata", headers=send, json={"ticker": "oldx3", "trade_date": "2024-05-20"})
    assert past.status_code == 200, past.text
    late = client.post("/api/instruments/metadata", headers=send, json={"ticker": "OLDX3", "trade_date": "2024-09-02"})
    assert late.status_code == 404 and "o último pregão foi em 28/06/2024" in late.text


def test_yahoo_close_returns_to_the_units_of_its_day():
    from app.market.data import yahoo_close

    class Source:
        def fetch(self, market, ticker, start, end):
            return MarketSeries(
                currency="BRL",
                exchange_timezone="America/Sao_Paulo",
                prices=(MarketPrice(date(2025, 3, 10), D("1.6")),),
                events=(MarketEvent("split:1", "split", date(2025, 6, 2), None, None, D("10"), D("1"), {}),),
            )

    assert yahoo_close("FICT3", date(2025, 3, 10), Source()) == D("16.0")
    assert yahoo_close("FICT3", date(2025, 3, 11), Source()) is None


def test_note_import_refuses_codes_not_traded_on_the_note_day(client, app, tmp_path):
    years = {
        2025: [
            Quote(date(2025, 3, 10), "ABCD3", "10", name="ABCD", isin="BRABCDACNOR0"),
            Quote(date(2025, 3, 7), "WXYZ3", "5", name="WXYZ", isin="BRWXYZACNOR0"),
        ]
    }
    years[2025] += every_weekday(2025)
    app.state.runtime.b3_history = B3History(
        tmp_path / "b3", client=FakeB3(years).client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    )
    cached(app, 2025)
    registered = register(client).json()
    send = headers(client, BASE)
    document = note_pdf(
        Note(
            [Deal("C", "ABCD3 ON", 100, "10.00"), Deal("C", "WXYZ3 ON", 100, "5.00")],
            broker_tax_id="43.815.158/0001-22",
        )
    )
    body = {
        "files": [{"name": "nota.pdf", "document": base64.b64encode(document).decode()}],
        "portfolio_id": registered["portfolio"]["id"],
    }
    refused = client.post("/api/brokerage-notes", headers=send, json=body)
    assert refused.status_code == 422
    assert "WXYZ3 não era mais negociado na B3 em 10/03/2025: o último pregão foi em 07/03/2025" in refused.text
    with Session(app.state.database.engine) as db:
        assert db.exec(select(Movement)).all() == []
    # The preview already says so, before the import is tried.
    preview = client.post("/api/brokerage-notes/preview", headers=send, json={"files": body["files"]}).json()
    assert preview["listing_problems"] == [
        "WXYZ3 não era mais negociado na B3 em 10/03/2025: o último pregão foi em 07/03/2025."
    ]


def test_preview_checks_the_ticker_chosen_for_a_security_named_by_name(client, app, tmp_path):
    years = {
        2025: [
            Quote(date(2025, 3, 10), "ABCD3", "10", name="ABCD", isin="BRABCDACNOR0"),
            Quote(date(2025, 3, 7), "WXYZ3", "5", name="WXYZ", isin="BRWXYZACNOR0"),
        ]
    }
    years[2025] += every_weekday(2025)
    app.state.runtime.b3_history = B3History(
        tmp_path / "b3", client=FakeB3(years).client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    )
    app.state.runtime.suggest_tickers = lambda key: []
    cached(app, 2025)
    register(client)
    send = headers(client, BASE)
    document = note_pdf(
        Note(
            [Deal("C", "FICTICIA ON NM", 100, "10.00"), Deal("C", "OUTRA S.A. PN N1", 10, "5.00")],
            legacy=True,
            broker_tax_id="43.815.158/0001-22",
        )
    )
    files = [{"name": "nota.pdf", "document": base64.b64encode(document).decode()}]
    preview = client.post(
        "/api/brokerage-notes/preview",
        headers=send,
        json={"files": files, "ticker_choices": {"FICTICIA ON": "ABCD3", "OUTRA PN": "WXYZ3"}},
    ).json()
    assert preview["ticker_checks"] == [
        {"specification": "FICTICIA ON", "ticker": "ABCD3", "name": "ABCD", "problem": None},
        {
            "specification": "OUTRA PN",
            "ticker": "WXYZ3",
            "name": "WXYZ",
            "problem": "WXYZ3 não era mais negociado na B3 em 10/03/2025: o último pregão foi em 07/03/2025.",
        },
    ]


class NotOnYahoo:
    def fetch(self, *args):
        raise YahooSymbolNotFound("Símbolo FICR3.SA não encontrado no Yahoo Finance.")


class YahooAdjusted:
    """Yahoo's split-adjusted closes for the same days."""

    def fetch(self, market, ticker, start, end):
        prices = tuple(
            MarketPrice(day, D("1"), adjustment_basis="split_adjusted", basis_date=date(2026, 1, 5))
            for day in (date(2025, 10, 30), date(2026, 1, 2))
        )
        return MarketSeries("BRL", "America/Sao_Paulo", prices, ())


def instrument_with_trade(app, ticker: str, day: date) -> int:
    with app.state.database.session() as db:
        instrument = Instrument(market="B3", ticker=ticker)
        db.add(instrument)
        db.flush()
        from app.models import InvestmentAccount, Portfolio, User

        user = User(name="Ana", email=f"{uuid4()}@example.com", password_hash="x")
        db.add(user)
        db.flush()
        portfolio = Portfolio(user_id=user.id, name="P", normalized_name="p")
        db.add(portfolio)
        db.flush()
        account = InvestmentAccount(user_id=user.id, default_currency="BRL")
        db.add(account)
        db.flush()
        db.add(
            Movement(
                user_id=user.id,
                instrument_id=instrument.id,
                portfolio_id=portfolio.id,
                investment_account_id=account.id,
                submission_id=str(uuid4()),
                movement_date=day,
                quantity=D("10"),
                unit_price=D("86"),
            )
        )
        db.commit()
        return instrument.id


def test_sync_stores_official_closes_even_when_yahoo_lost_the_code(app, tmp_path):
    years = ticker_change_years()
    years[2026] = [Quote(date(2026, 1, 2), "FICJ3", "88", isin="BRFICJACNOR1")]
    history = B3History(tmp_path / "b3", client=FakeB3(years).client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP)))
    app.state.database.initialize()
    instrument_id = instrument_with_trade(app, "FICR3", date(2025, 10, 29))
    assert synchronize_instrument(
        app.state.database, instrument_id, end=date(2026, 1, 5), client=NotOnYahoo(), history=history
    )
    with Session(app.state.database.engine) as db:
        prices = {
            p.trading_date: p
            for p in db.exec(select(DailyPrice).where(DailyPrice.instrument_id == instrument_id)).all()
        }
        sync = db.exec(select(MarketDataSync).where(MarketDataSync.instrument_id == instrument_id)).one()
    # The old code's sessions, then the new code's, as traded each day.
    assert [prices[d].close for d in sorted(prices)] == [
        D(v) for v in ("86.10", "86.40", "86.99", "87.27", "87.50", "88")
    ]
    assert {p.adjustment_basis for p in prices.values()} == {"unadjusted"} and {p.source for p in prices.values()} == {
        "b3_cotahist"
    }
    assert sync.status == "ready"
    # Unknown everywhere: still an error.
    other = instrument_with_trade(app, "NADA3", date(2025, 10, 29))
    assert not synchronize_instrument(
        app.state.database, other, end=date(2026, 1, 5), client=NotOnYahoo(), history=history
    )


def test_official_closes_replace_yahoo_closes_for_the_same_days(app, tmp_path):
    years = ticker_change_years()
    years[2026] = [Quote(date(2026, 1, 2), "FICJ3", "88", isin="BRFICJACNOR1")]
    history = B3History(tmp_path / "b3", client=FakeB3(years).client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP)))
    app.state.database.initialize()
    instrument_id = instrument_with_trade(app, "FICJ3", date(2025, 10, 29))
    for _ in range(2):  # Yahoo first, then again: the official close stays.
        assert synchronize_instrument(
            app.state.database, instrument_id, end=date(2026, 1, 5), client=YahooAdjusted(), history=history
        )
    with Session(app.state.database.engine) as db:
        prices = {
            p.trading_date: p
            for p in db.exec(select(DailyPrice).where(DailyPrice.instrument_id == instrument_id)).all()
        }
    assert prices[date(2025, 10, 30)].close == D("86.40") and prices[date(2025, 10, 30)].source == "b3_cotahist"
    assert prices[date(2026, 1, 2)].close == D("88")


class YahooOnAHoliday:
    """Yahoo repeats the previous close on a day B3 was closed."""

    def fetch(self, market, ticker, start, end):
        prices = tuple(
            MarketPrice(day, D("8.60"), adjustment_basis="split_adjusted", basis_date=date(2026, 1, 5))
            for day in (date(2025, 11, 20), date(2026, 1, 5))
        )
        return MarketSeries("BRL", "America/Sao_Paulo", prices, ())


def test_closes_on_days_without_an_official_session_are_dropped(app, tmp_path):
    years = ticker_change_years()
    years[2025].append(Quote(date(2025, 11, 21), "FICJ3", "87.60", isin="BRFICJACNOR1"))
    years[2026] = [Quote(date(2026, 1, 2), "FICJ3", "88", isin="BRFICJACNOR1")]
    history = B3History(tmp_path / "b3", client=FakeB3(years).client(), now=clock(datetime(2026, 1, 5, 12, tzinfo=SP)))
    app.state.database.initialize()
    instrument_id = instrument_with_trade(app, "FICJ3", date(2025, 10, 29))
    assert synchronize_instrument(
        app.state.database, instrument_id, end=date(2026, 1, 5), client=YahooOnAHoliday(), history=history
    )
    with Session(app.state.database.engine) as db:
        days = {
            p.trading_date: p.source
            for p in db.exec(select(DailyPrice).where(DailyPrice.instrument_id == instrument_id)).all()
        }
    assert date(2025, 11, 20) not in days  # holiday inside the published period
    assert days[date(2026, 1, 5)] == "yahoo"  # today: not published by B3 yet


def test_suggests_the_current_code_for_a_note_name_on_the_note_day(tmp_path, database):
    from app.market.listed_securities import names_match, note_suggestions

    assert names_match("MOVIDA", "MOVIDA PARTI") and names_match("AES TIETE E", "AES TIETE EN")
    assert not names_match("BANCO PAN", "BANCO INTER") and not names_match("TIETE", "AES TIETE")
    history = B3History(
        tmp_path, client=FakeB3(ticker_change_years()).client(), now=clock(datetime(2026, 1, 5, tzinfo=SP))
    )
    with database.session() as db:
        # The note day's code was FICR3; the security trades as FICJ3 now.
        assert note_suggestions(db, history, "FICTICIA S.A. ON", {date(2025, 10, 30)}) == [
            ("FICJ3", "FICTICIA, negociada como FICR3 na data da nota")
        ]
        assert note_suggestions(db, history, "FICTICIA ON", {date(2025, 11, 4)}) == [("FICJ3", "FICTICIA")]
        assert note_suggestions(db, history, "FICTICIA PN", {date(2025, 10, 30)}) == []  # other class
        assert note_suggestions(db, history, "OUTRA PN", {date(2025, 10, 30)}) == [("OUTR4", "OUTRA")]


def test_note_suggestions_leave_out_subscription_receipts_unless_the_note_names_one(tmp_path, database):
    from app.market.listed_securities import note_suggestions

    day = date(2025, 10, 30)
    years = {
        2025: [
            Quote(day, "OUTR4", "5", name="OUTRA", specification="PN N1", isin="BROUTRACNPR0"),
            Quote(day, "OUTR10", "4.90", name="OUTRA", specification="PN REC N1", bdi="10", isin="BROUTRR01PR0"),
        ]
    }
    history = B3History(tmp_path, client=FakeB3(years).client(), now=clock(datetime(2026, 1, 5, tzinfo=SP)))
    with database.session() as db:
        assert note_suggestions(db, history, "OUTRA PN", {day}) == [("OUTR4", "OUTRA")]
        assert note_suggestions(db, history, "OUTRA PN REC", {day}) == [("OUTR10", "OUTRA")]


def test_warmup_fetches_current_and_traded_years_first_and_serves_requests_next(client, app, tmp_path):
    from app.market.warmup import B3Warmup

    years = {year: [Quote(date(year, 3, 2), "FICT3", "5")] for year in range(2021, 2027)}
    b3 = FakeB3(years)
    app.state.runtime.b3_history = B3History(
        tmp_path / "b3", client=b3.client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    )
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    payload = {
        **trade_payload(portfolio["id"], account["id"], str(uuid4()), trade_date="2022-05-02"),
        "ticker": "FICT3",
    }
    assert client.post("/api/listed/movements", headers=headers(client, BASE), json=payload).status_code == 201
    warmup = B3Warmup(app.state.database, app.state.runtime.b3_history, since=2023, today=lambda: date(2026, 1, 5))
    assert warmup.plan() == [2026, 2022, 2025, 2024, 2023]
    warmup._order = warmup.plan()
    while warmup.run_once(0):
        if len(b3.downloads) == 2 and 2021 not in b3.downloads:
            warmup.request(2021)  # The form picked a date in 2021.
    assert list(b3.downloads) == [2026, 2022, 2021, 2025, 2024, 2023]
    assert all(count == 1 for count in b3.downloads.values())


def test_warmup_goes_on_to_the_other_years_when_the_current_one_fails(tmp_path, database):
    from app.market.warmup import RETRY_SECONDS, B3Warmup

    # B3 has no file for 2026 yet.
    b3 = FakeB3({year: [Quote(date(year, 3, 2), "FICT3", "5")] for year in (2024, 2025)})
    history = B3History(tmp_path, client=b3.client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP)))
    warmup = B3Warmup(database, history, since=2024, today=lambda: date(2026, 1, 5))
    warmup._order = warmup.plan()
    assert [warmup.run_once(0) for _ in range(4)] == [True, True, True, False]
    assert history.cached(2025) and history.cached(2024)
    assert warmup.next_year(RETRY_SECONDS - 1) is None and warmup.next_year(RETRY_SECONDS) == 2026


def test_warmup_merges_cached_years_missing_from_a_new_database(tmp_path, database):
    from app.market.warmup import B3Warmup

    years = ticker_change_years()
    years[2026] = [Quote(date(2026, 1, 2), "FICJ3", "88", isin="BRFICJACNOR1")]
    b3 = FakeB3(years)
    history = B3History(tmp_path, client=b3.client(), now=clock(datetime(2026, 1, 5, 22, tzinfo=SP)))
    assert history.ensure_year(2025) and history.ensure_year(2026)  # Cache left by another database.
    warmup = B3Warmup(database, history, since=2025, today=lambda: date(2026, 1, 5))
    warmup._order = warmup.plan()
    while warmup.run_once(0):
        pass
    with database.session() as db:
        assert [row.ticker for row in ticker_chain(db, "FICJ3")] == ["FICR3", "FICJ3"]
    assert all(count == 1 for count in b3.downloads.values())


def test_a_server_killed_mid_download_does_not_hold_the_year_after_a_restart(tmp_path):
    import subprocess
    import sys
    import time

    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import sys, time; from pathlib import Path; from app.sources.b3_history import B3History\n"
                "history = B3History(Path(sys.argv[1]))\n"
                "with history._file_lock(2025):\n"
                "    (Path(sys.argv[1]) / 'cotahist_2025_partial.zip').write_bytes(b'cut')\n"
                "    print('locked', flush=True); time.sleep(60)\n"
            ),
            str(tmp_path),
        ],
        stdout=subprocess.PIPE,
        text=True,
        cwd=Path(__file__).resolve().parents[2],
    )
    try:
        assert holder.stdout.readline().strip() == "locked"
        from app.sources.b3_history import _try_lock

        with open(tmp_path / "cotahist_2025.lock", "a+b") as handle:
            assert not _try_lock(handle)  # Held while the other server lives.
    finally:
        holder.kill()
        holder.wait()
    b3 = FakeB3({2025: [Quote(date(2025, 3, 10), "FICT3", "10")]})
    history = B3History(tmp_path, client=b3.client(), now=clock(datetime(2026, 1, 5, tzinfo=SP)))
    started = time.monotonic()
    assert history.ensure_year(2025)
    assert time.monotonic() - started < 5
    assert not list(tmp_path.glob("*.zip"))  # The cut download is gone.


def test_a_trade_check_waits_for_the_years_after_it_instead_of_missing_a_ticker_change(tmp_path, database):
    years = ticker_change_years()
    years[2024] = [Quote(date(2024, 5, 2), "FICR3", "50", isin="BRFICRACNOR0")]
    history = B3History(tmp_path, client=FakeB3(years).client(), now=clock(datetime(2025, 12, 31, 22, tzinfo=SP)))
    with database.session() as db:
        assert history.ensure_year(2024)
        # 2025, where FICR3 became FICJ3, is not here yet: no verdict.
        assert check_traded(db, history, "FICJ3", date(2024, 5, 2), download=False) == "pending"
        assert check_traded(db, history, "FICJ3", date(2024, 5, 2)) == "ok"


def test_a_sync_with_nothing_new_skips_the_official_closes_documents_and_credits(app, tmp_path, monkeypatch):
    """The second sync of the day reconciles nothing again; a B3 file that
    changed, or an explicit range, does the work once more."""
    from app.market import data as market_data

    years = ticker_change_years()
    years[2026] = [Quote(date(2026, 1, 2), "FICJ3", "88", isin="BRFICJACNOR1")]
    now = clock(datetime(2026, 1, 5, 22, tzinfo=SP))
    history = B3History(tmp_path / "b3", client=FakeB3(years).client(), now=now)
    app.state.database.initialize()
    instrument_id = instrument_with_trade(app, "FICR3", date(2025, 10, 29))
    calls = {"store": 0, "documents": 0, "credits": 0}
    import app.listed.analytics as analytics

    store, documents, credits = (
        market_data.store_b3_prices,
        market_data.apply_documents,
        analytics.recognize_distributions,
    )
    monkeypatch.setattr(
        market_data, "store_b3_prices", lambda *a, **k: calls.__setitem__("store", calls["store"] + 1) or store(*a, **k)
    )
    monkeypatch.setattr(
        market_data,
        "apply_documents",
        lambda *a, **k: calls.__setitem__("documents", calls["documents"] + 1) or documents(*a, **k),
    )
    monkeypatch.setattr(
        analytics,
        "recognize_distributions",
        lambda *a, **k: calls.__setitem__("credits", calls["credits"] + 1) or credits(*a, **k),
    )

    def sync(**kwargs):
        assert synchronize_instrument(
            app.state.database, instrument_id, end=date(2026, 1, 5), client=NotOnYahoo(), history=history, **kwargs
        )

    sync()
    assert calls == {"store": 1, "documents": 1, "credits": 1}
    sync()
    assert calls == {"store": 1, "documents": 1, "credits": 1}  # Nothing new: nothing done again.
    with Session(app.state.database.engine) as db:
        sync_row = db.exec(select(MarketDataSync).where(MarketDataSync.instrument_id == instrument_id)).one()
        assert (
            set(json.loads(sync_row.official_marks)) == {"2025", "2026"}
            and sync_row.documents_mark
            and sync_row.credits_mark
        )
    # B3 published again: the current year's file is rebuilt, and stored again.
    years[2026].append(Quote(date(2026, 1, 5), "FICJ3", "89", isin="BRFICJACNOR1"))
    history.client = FakeB3(years).client()
    history._build(2026)
    sync()
    assert calls["store"] == 2 and calls["documents"] == 1
    with Session(app.state.database.engine) as db:
        assert db.exec(
            select(DailyPrice.close).where(
                DailyPrice.instrument_id == instrument_id, DailyPrice.trading_date == date(2026, 1, 5)
            )
        ).one() == D("89")
    # An explicit range: everything again.
    sync(start=date(2025, 10, 29))
    assert calls == {"store": 3, "documents": 2, "credits": 2}


def test_a_copy_built_before_the_evening_publication_is_rebuilt_once_it_is_out(tmp_path):
    # The round of 01/12 at 18:35 (B3 publishes at 21:00): the file had 30/11.
    b3 = FakeB3({2026: [Quote(date(2026, 11, 30), "FICT3", "10")]})
    now = datetime(2026, 12, 1, 18, 35, tzinfo=SP)
    history = B3History(tmp_path, client=b3.client(), now=lambda: now)
    assert history.ensure_year(2026) and b3.downloads[2026] == 1
    # At 21:10, less than three hours later, the day's file may be in.
    b3.years[2026].append(Quote(date(2026, 12, 1), "FICT3", "11"))
    now = datetime(2026, 12, 1, 21, 10, tzinfo=SP)
    history.ensure_year(2026)
    assert b3.downloads[2026] == 2 and history.through(2026) == date(2026, 12, 1)
