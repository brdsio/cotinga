"""The update queue: what is held first, then what was sold; the quote of
the minute; the status line's view of it."""

import threading
import time
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import ANY
from uuid import uuid4

from sqlmodel import Session, select

from app.market.data import QUOTE_MIN_AGE, queue_sync, quote_due, refresh_quote
from app.market.refresh_queue import RefreshFailure, RefreshQueue
from app.models import CurrentQuote, DailyPrice, Instrument, Movement
from app.sources.market_source import MarketPrice, MarketSeries
from app.sources.yahoo import YahooError, YahooSymbolNotFound
from tests.conftest import register
from tests.listed.test_investments import headers, trade_payload


def run_all(queue: RefreshQueue, items):
    queue.enqueue(items)
    queue.start()
    assert queue.wait_idle(timeout=10)
    queue.stop()


def test_held_instruments_go_before_sold_ones_and_quotes_before_syncs():
    order = []
    queue = RefreshQueue(lambda kind, instrument_id: order.append((kind, instrument_id)))
    run_all(
        queue,
        [(1, "sync", "closed"), (2, "sync", "open"), (3, "quote", "closed"), (4, "quote", "open"), (5, "sync", "open")],
    )
    assert order == [("quote", 4), ("sync", 2), ("sync", 5), ("quote", 3), ("sync", 1)]


def test_external_pending_sync_without_a_position_joins_closed_group(client, app):
    register(client)
    runtime = app.state.runtime
    with runtime.database.session() as db:
        instrument = Instrument(market="B3", ticker="TEST3")
        db.add(instrument)
        db.flush()
        instrument_id = instrument.id
        queue_sync(db, instrument_id)
    assert runtime.queue_external_syncs() == 1
    assert runtime.refresh_queue.snapshot()["groups"]["closed"]["queued"] == [instrument_id]


def test_closed_waits_for_held_download_even_after_pause():
    order = []
    queue = RefreshQueue(lambda kind, instrument_id: order.append(instrument_id), group_pause=0)
    queue.plan(["slow", "other"])
    queue.expect([(2, "open"), (3, "closed")])
    queue.enqueue([(1, "sync", "closed")])
    queue.start()
    try:
        assert not queue.wait_drained(timeout=0.2)
        queue.enqueue([(2, "sync", "open")])
        queue.step_finished("slow")
        assert queue.wait_drained(timeout=5)
        assert order == [2, 1]
    finally:
        queue.stop()


def test_failed_download_releases_closed_when_held_sync_never_arrives():
    order = []
    queue = RefreshQueue(lambda kind, instrument_id: order.append(instrument_id), group_pause=0)
    queue.plan(["slow"])
    queue.expect([(2, "open")])
    queue.enqueue([(1, "sync", "closed")])
    queue.start()
    try:
        assert not queue.wait_drained(timeout=0.2)
        queue.step_finished("slow", failed=True)
        assert queue.wait_idle(timeout=5)
        assert order == [1]
    finally:
        queue.stop()


def test_syncs_queued_later_with_a_lower_rank_go_first_inside_their_group():
    # The stocks' syncs go in at once (B3 needs no file of the day); the
    # Treasury's bonds, whose file comes moments later, still run before them.
    order = []
    queue = RefreshQueue(lambda kind, instrument_id: order.append((kind, instrument_id)))
    ranks = {1: 4, 2: 4, 3: 0, 4: 3, 9: 0}
    queue.enqueue([(1, "sync", "open"), (2, "sync", "open")], rank=ranks.get)
    queue.enqueue([(4, "sync", "open"), (9, "sync", "closed")], rank=ranks.get)
    queue.enqueue([(3, "sync", "open")], rank=ranks.get)
    queue.start()
    assert queue.wait_idle(timeout=10)
    queue.stop()
    assert order == [("sync", 3), ("sync", 4), ("sync", 1), ("sync", 2), ("sync", 9)]


def test_an_instrument_waits_once_and_a_sync_replaces_its_waiting_quote():
    order = []
    queue = RefreshQueue(lambda kind, instrument_id: order.append((kind, instrument_id)))
    assert queue.enqueue([(1, "quote", "open"), (1, "quote", "open"), (2, "quote", "open")]) == 2
    assert queue.enqueue([(1, "sync", "open")]) == 1  # Replaces the quote: it fetches the quote too.
    assert queue.enqueue([(1, "quote", "open")]) == 0  # Not behind its own sync.
    queue.start()
    assert queue.wait_idle(timeout=10)
    queue.stop()
    assert order == [("quote", 2), ("sync", 1)]
    snapshot = queue.snapshot()
    # Only the full syncs are counted: the quote of the minute is not announced.
    assert snapshot["groups"]["open"] == {
        "total": 1,
        "done": 1,
        "failed": 0,
        "waiting": 0,
        "quotes_pending": False,
        "queued": [],
        "completed_at": ANY,
    }


def test_the_round_counts_what_runs_and_keeps_the_last_failure_until_a_success():
    gate = threading.Event()
    outcome = {3: RefreshFailure("Código não encontrado nas fontes de cotação.")}

    def run(kind, instrument_id):
        gate.wait(timeout=10)
        if instrument_id in outcome:
            raise outcome[instrument_id]

    queue = RefreshQueue(run)
    queue.enqueue([(1, "quote", "open"), (3, "quote", "open"), (7, "sync", "closed")])
    queue.start()
    busy = queue.snapshot()
    assert busy["busy"] and busy["running"]["instrument_id"] == 1 and busy["groups"]["open"]["quotes_pending"]
    assert busy["groups"]["closed"] == {
        "total": 1,
        "done": 0,
        "failed": 0,
        "waiting": 1,
        "quotes_pending": False,
        "queued": [7],
        "completed_at": None,  # Its round is not over.
    }
    gate.set()
    assert queue.wait_idle(timeout=10)
    done = queue.snapshot()
    assert not done["busy"] and done["running"] is None and done["last_completed_at"] is not None
    assert done["groups"]["open"] == {
        "total": 0,
        "done": 0,
        "failed": 0,
        "waiting": 0,
        "quotes_pending": False,
        "queued": [],
        "completed_at": ANY,
    }
    assert done["failures"] == {3: "Código não encontrado nas fontes de cotação."}
    # Only the investor's own instruments are counted.
    assert queue.snapshot(only={7})["groups"] == {
        "open": {
            "total": 0,
            "done": 0,
            "failed": 0,
            "waiting": 0,
            "quotes_pending": False,
            "queued": [],
            "completed_at": ANY,
        },
        "closed": {
            "total": 1,
            "done": 1,
            "failed": 0,
            "waiting": 0,
            "quotes_pending": False,
            "queued": [],
            "completed_at": ANY,
        },
    }
    outcome.clear()
    queue.enqueue([(3, "quote", "open")])
    assert queue.wait_idle(timeout=10)
    assert queue.snapshot()["failures"] == {} and queue.snapshot()["groups"]["closed"]["total"] == 0  # A new round.
    queue.stop()


def quote_at(updated: datetime) -> CurrentQuote:
    return CurrentQuote(
        instrument_id=1, price=Decimal("10"), quoted_at=updated, currency="BRL", source="yahoo", updated_at=updated
    )


def test_a_quote_is_due_every_minute_while_b3_is_open_and_once_after_the_close():
    tz = timezone(timedelta(hours=-3))
    session_time = datetime(2026, 11, 26, 14, 0, tzinfo=tz)  # A Thursday.
    assert quote_due(None, now=session_time)
    assert quote_due(quote_at(session_time - timedelta(minutes=1)), now=session_time)
    assert not quote_due(quote_at(session_time - QUOTE_MIN_AGE + timedelta(seconds=5)), now=session_time)
    # Before 10:00 and after 18:30 the session is over: once after the close only.
    before = datetime(2026, 11, 26, 9, 55, tzinfo=tz)
    assert not quote_due(quote_at(datetime(2026, 11, 25, 19, 0, tzinfo=tz)), now=before)
    assert quote_due(quote_at(datetime(2026, 11, 26, 18, 0, tzinfo=tz)), now=datetime(2026, 11, 26, 18, 31, tzinfo=tz))
    assert not quote_due(
        quote_at(datetime(2026, 11, 26, 18, 31, tzinfo=tz)), now=datetime(2026, 11, 26, 18, 40, tzinfo=tz)
    )
    # A holiday on a weekday: nothing moves.
    assert not quote_due(quote_at(session_time - timedelta(hours=2)), now=session_time, is_session=lambda day: False)
    evening = datetime(2026, 11, 26, 21, 0, tzinfo=tz)
    assert quote_due(quote_at(datetime(2026, 11, 26, 17, 0, tzinfo=tz)), now=evening)  # Before the close: once more.
    assert not quote_due(quote_at(datetime(2026, 11, 26, 19, 0, tzinfo=tz)), now=evening)  # The close is in.
    saturday = datetime(2026, 11, 28, 11, 0, tzinfo=tz)
    assert not quote_due(quote_at(datetime(2026, 11, 27, 19, 0, tzinfo=tz)), now=saturday)


def first_instrument(app) -> int:
    with Session(app.state.database.engine) as db:
        return db.exec(select(Instrument.id)).one()


def test_refresh_quote_stores_the_price_of_the_moment_and_when_it_was_asked(client, app, post_headers):
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json=trade_payload(portfolio["id"], account["id"], str(uuid4())),
    )
    instrument_id = first_instrument(app)

    class Quotes:
        price = Decimal("30")
        timestamp = datetime(2025, 1, 20, 14, 0, tzinfo=timezone(timedelta(hours=-3)))
        calls = 0

        def fetch(self, market, ticker, start, end):
            self.calls += 1
            # The close of the session before the quote: a newer close would stand above it.
            close = MarketPrice(date(2025, 1, 17), Decimal("29"), None, None, None, "split_adjusted", end)
            return MarketSeries("BRL", "America/Sao_Paulo", (close,), (), self.price, self.timestamp)

    quotes = Quotes()
    assert refresh_quote(app.state.database, instrument_id, client=quotes)
    with Session(app.state.database.engine) as db:
        stored = db.exec(select(CurrentQuote)).one()
        first_update = stored.updated_at
        assert (stored.price, stored.quoted_at) == (Decimal("30"), quotes.timestamp)
        assert db.exec(select(DailyPrice)).one().close == Decimal("29")
    # The same price again: the quote was asked for, and the screen says when.
    assert refresh_quote(app.state.database, instrument_id, client=quotes)
    with Session(app.state.database.engine) as db:
        assert db.exec(select(CurrentQuote)).one().updated_at >= first_update
    assert quotes.calls == 2
    position = client.get("/api/positions").json()[0]
    assert position["current_price"] == "30" and position["current_price_updated_at"] is not None


def test_refresh_quote_failures_tell_the_screen_what_failed_not_where(client, app, post_headers):
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json=trade_payload(portfolio["id"], account["id"], str(uuid4())),
    )
    instrument_id = first_instrument(app)

    class Unknown:
        def fetch(self, *args):
            raise YahooSymbolNotFound("PETR4.SA")

    class Down:
        def fetch(self, *args):
            raise YahooError("HTTP 429")

    for source, message in (
        (Unknown(), "Código não encontrado nas fontes de cotação."),
        (Down(), "Não foi possível atualizar a cotação."),
    ):
        try:
            refresh_quote(app.state.database, instrument_id, client=source)
        except RefreshFailure as exc:
            assert str(exc) == message
        else:
            raise AssertionError("A falha deveria chegar à fila")


def test_the_screen_asks_for_its_own_listed_quotes_ahead_of_the_rest(client, app, post_headers):
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json=trade_payload(portfolio["id"], account["id"], str(uuid4())),
    )
    instrument_id = first_instrument(app)
    with Session(app.state.database.engine) as db:
        other = Instrument(market="B3", ticker="VALE3")
        db.add(other)
        db.commit()
        db.refresh(other)
        other_id = other.id
    started = threading.Event()
    gate = threading.Event()

    def run(kind, item):
        started.set()
        gate.wait(timeout=10)

    queue = RefreshQueue(run)
    queue.enqueue([(other_id, "sync", "closed")])
    app.state.runtime.refresh_queue = queue
    idle = client.get("/api/market-data/activity").json()
    assert idle["queue"]["busy"] is False and idle["queue"]["groups"]["closed"]["total"] == 0  # Not the investor's.
    queue.start()
    started.wait(timeout=10)
    # Someone else's instrument never enters as the investor's own.
    response = client.post(
        "/api/market-data/refresh",
        headers=headers(client, post_headers),
        json={"instrument_ids": [instrument_id, other_id]},
    )
    assert response.status_code == 202, response.text
    activity = response.json()
    assert activity["queue"]["busy"] is True and activity["queue"]["running"] is None  # The other's sync is not shown.
    assert activity["queue"]["groups"]["open"] == {
        "total": 0,
        "done": 0,
        "failed": 0,
        "waiting": 0,
        "quotes_pending": True,
        "queued": [],
        "completed_at": ANY,
    }
    assert [item["ticker"] for item in activity["instruments"]] == ["PETR4"]
    gate.set()
    assert queue.wait_idle(timeout=10)
    done = client.get("/api/market-data/activity").json()["queue"]
    assert done["groups"]["open"]["quotes_pending"] is False and done["last_completed_at"] is not None
    # A quote just fetched is not asked for again within the minute.
    with Session(app.state.database.engine) as db:
        db.add(
            CurrentQuote(
                instrument_id=instrument_id,
                price=Decimal("30"),
                quoted_at=datetime.now(UTC),
                currency="BRL",
                source="yahoo",
            )
        )
        db.commit()
    again = client.post(
        "/api/market-data/refresh", headers=headers(client, post_headers), json={"instrument_ids": [instrument_id]}
    ).json()
    assert again["queue"]["busy"] is False
    queue.stop()
    # Without the sync (tests, a server without network) nothing is queued.
    app.state.runtime.refresh_queue = RefreshQueue(run)
    off = client.post(
        "/api/market-data/refresh", headers=headers(client, post_headers), json={"instrument_ids": [instrument_id]}
    ).json()
    assert off["queue"]["groups"]["open"]["total"] == 0
    with Session(app.state.database.engine) as db:
        assert db.exec(select(Movement)).one().instrument_id == instrument_id


def test_the_snapshot_names_who_waits_for_a_sync_in_the_order_they_run():
    gate = threading.Event()
    queue = RefreshQueue(lambda kind, instrument_id: gate.wait(timeout=10))
    queue.enqueue([(1, "sync", "open"), (9, "sync", "closed"), (4, "quote", "open"), (5, "sync", "open")])
    queue.enqueue([(4, "sync", "open")])  # Replaces its waiting quote: listed once.
    queue.start()
    try:
        groups = queue.snapshot()["groups"]
        # 1 runs; the quote of the minute is not listed.
        assert groups["open"]["queued"] == [5, 4]
        assert groups["closed"]["queued"] == [9]
        assert queue.snapshot(only={4, 9})["groups"]["open"]["queued"] == [4]
    finally:
        gate.set()
        assert queue.wait_idle(timeout=10)
        queue.stop()


def test_the_downloads_keep_the_round_open_until_the_last_one_ends():
    queue = RefreshQueue(lambda kind, instrument_id: None)
    queue.plan(["preços do Tesouro Direto", "cadastro de fundos da CVM"])
    planned = queue.snapshot()
    # The screen sees every download from the start, nothing queued yet.
    assert planned["busy"] and planned["last_completed_at"] is None
    assert planned["steps"] == [
        {"name": "preços do Tesouro Direto", "state": "waiting"},
        {"name": "cadastro de fundos da CVM", "state": "waiting"},
    ]
    queue.start()
    try:
        queue.step_started("preços do Tesouro Direto")
        queue.step_finished("preços do Tesouro Direto")
        queue.enqueue([(1, "sync", "open")])  # The bonds go in once their file is.
        assert not queue.wait_idle(timeout=0.5)  # The funds' download is not over.
        assert queue.snapshot()["last_completed_at"] is None
        queue.step_started("cadastro de fundos da CVM")
        queue.enqueue([(2, "sync", "open")])  # Queued before its step ends: same round.
        queue.step_finished("cadastro de fundos da CVM", failed=True)
        assert queue.wait_idle(timeout=10)
        done = queue.snapshot()
        assert done["groups"]["open"]["total"] == 2 and done["groups"]["open"]["done"] == 2
        assert not done["busy"] and done["last_completed_at"] is not None
        assert [step["state"] for step in done["steps"]] == ["done", "failed"]
        # The next round starts clean.
        queue.enqueue([(3, "quote", "open")])
        assert queue.wait_idle(timeout=10)
        assert queue.snapshot()["steps"] == [] and queue.snapshot()["groups"]["open"]["total"] == 0
    finally:
        queue.stop()


def test_who_waits_for_files_is_listed_from_the_start_after_the_queued():
    gate = threading.Event()
    queue = RefreshQueue(lambda kind, instrument_id: gate.wait(timeout=10), 0)
    queue.plan(["cadastro de fundos da CVM"])
    queue.expect([(5, "open"), (4, "open"), (8, "closed")], rank={5: 2, 4: 1, 8: 1}.get)
    queue.enqueue([(1, "sync", "open"), (2, "sync", "open")])  # The stocks' files are in.
    queue.start()
    try:
        groups = queue.snapshot()["groups"]
        # 1 runs; 2 is queued; the funds follow by their rank. Announced is not waiting.
        assert groups["open"]["queued"] == [2, 4, 5] and groups["open"]["waiting"] == 1
        assert groups["closed"]["queued"] == [8] and groups["closed"]["total"] == 0
        assert queue.snapshot(only={5})["groups"]["open"]["queued"] == [5]
        queue.step_started("cadastro de fundos da CVM")
        queue.enqueue([(5, "sync", "open"), (4, "sync", "open")], rank={5: 2, 4: 1}.get)
        queue.step_finished("cadastro de fundos da CVM")
        # Queued, they are listed once; the downloads over, nothing is announced.
        assert queue.snapshot()["groups"]["open"]["queued"] == [2, 4, 5]
        assert queue.snapshot()["groups"]["closed"]["queued"] == []
    finally:
        gate.set()
        assert queue.wait_idle(timeout=10)
        queue.stop()


def test_what_is_held_is_complete_while_what_was_sold_still_runs():
    gate = threading.Event()
    queue = RefreshQueue(lambda kind, instrument_id: instrument_id == 2 and gate.wait(timeout=10), 0)
    before = datetime(2026, 12, 4, 10, 42, tzinfo=UTC)
    queue.restore_completed(before)
    queue.plan(["preços do Tesouro Direto"])
    queue.enqueue([(1, "sync", "open"), (2, "sync", "closed")])
    queue.start()
    try:
        # The downloads hold both groups, with nothing of their own left.
        assert queue.wait_drained(timeout=0.5) is False
        assert queue.snapshot()["groups"]["open"]["completed_at"] == before
        queue.step_started("preços do Tesouro Direto")
        queue.step_finished("preços do Tesouro Direto")
        deadline = time.monotonic() + 10
        while queue.snapshot()["groups"]["open"]["completed_at"] == before and time.monotonic() < deadline:
            time.sleep(0.01)
        running = queue.snapshot()
        assert running["running"]["instrument_id"] == 2
        assert running["groups"]["open"]["completed_at"] > before
        assert running["groups"]["closed"]["completed_at"] == before
        assert running["last_completed_at"] == before
    finally:
        gate.set()
        assert queue.wait_idle(timeout=10)
        queue.stop()
    done = queue.snapshot()
    assert done["groups"]["closed"]["completed_at"] > done["groups"]["open"]["completed_at"]
    assert done["last_completed_at"] == done["groups"]["closed"]["completed_at"]


def test_what_was_sold_waits_a_moment_after_what_is_held():
    finished: dict[int, float] = {}
    queue = RefreshQueue(lambda kind, instrument_id: finished.setdefault(instrument_id, time.monotonic()), 0.3)
    queue.enqueue([(1, "sync", "open"), (2, "sync", "closed")])
    queue.start()
    try:
        assert queue.wait_idle(timeout=10)
    finally:
        queue.stop()
    # The screen reloads the wallet before the sold ones compete with it.
    assert finished[2] - finished[1] >= 0.25
