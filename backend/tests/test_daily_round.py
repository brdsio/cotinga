"""The daily round: every source downloads at once and each market goes
into the queue as soon as its own files are in."""

import asyncio
import threading
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from app import jobs
from app.market.refresh_queue import RefreshQueue
from app.market.rounds import last_round, record_round
from app.models import BOND_MARKET, FUND_MARKET


def test_each_market_goes_into_the_queue_when_its_files_are_in(monkeypatch):
    slow = threading.Event()
    queued: list[str] = []
    queue = RefreshQueue(lambda kind, instrument_id: None)

    def enqueue(markets):
        for market in ("B3", FUND_MARKET, BOND_MARKET, "SND"):
            if markets(market):
                queued.append(market)
        return 1

    def funds_registry():
        # The CVM is slow: the bonds' prices are queued before it ends.
        assert slow.wait(timeout=10)

    def bonds(*args):
        snapshot = queue.snapshot()
        assert {step["name"]: step["state"] for step in snapshot["steps"]}["cadastro de fundos da CVM"] == "running"

    announced: list[str] = []

    def expect(markets):
        announced.extend(market for market in ("B3", FUND_MARKET, BOND_MARKET, "SND") if markets(market))

    def after_bonds(markets):
        count = enqueue(markets)
        if queued[-1:] == [BOND_MARKET]:
            slow.set()
        return count

    corporate = SimpleNamespace(
        ensure_registry=lambda: None, ensure_indicatives=lambda: None, ensure_securitized=lambda: None
    )
    runtime = SimpleNamespace(
        database=None,
        refresh_queue=queue,
        b3_warmup=None,
        corporate_data=corporate,
        fund_data=SimpleNamespace(
            ensure_registry=funds_registry,
            ensure_recent=lambda *args: None,
            ensure_redemption_terms=lambda: None,
            ensure_fip=lambda: None,
            revise_open_months=lambda: [],
        ),
        tesouro_data=SimpleNamespace(ensure=bonds),
        bank_issuers=SimpleNamespace(refresh=lambda: (_ for _ in ()).throw(RuntimeError("IF.data fora do ar"))),
        queue_daily_syncs=after_bonds,
        expect_daily_syncs=expect,
    )
    monkeypatch.setattr(jobs, "merge_renamed_instruments", lambda db: slow.wait(timeout=10))
    monkeypatch.setattr(jobs.benchmarks, "refresh", lambda db: None)
    monkeypatch.setattr(jobs.listed_funds, "refresh", lambda db: None)

    assert asyncio.run(jobs.daily_round(runtime)) == 4
    # Every market the round lets in is announced before any file arrives.
    assert announced == ["B3", FUND_MARKET, BOND_MARKET, "SND"]
    # The bonds went in while the CVM (and the B3 codes) still downloaded.
    assert queued[0] == BOND_MARKET and set(queued) == {"B3", FUND_MARKET, BOND_MARKET, "SND"}
    states = {step["name"]: step["state"] for step in queue.snapshot()["steps"]}
    assert states["cadastro de instituições do Banco Central"] == "failed"
    assert all(state in ("done", "failed") for state in states.values())


def test_the_older_cvm_months_are_revised_after_the_new_prices(monkeypatch):
    order: list[str] = []
    queue = RefreshQueue(lambda kind, instrument_id: order.append(f"sync {instrument_id}"))
    queue.start()

    def queue_daily_syncs(markets):
        ids = [1] if markets(FUND_MARKET) else []
        queue.enqueue((instrument_id, "sync", "open") for instrument_id in ids)
        return len(ids)

    def revise():
        # The fund synced with the new month before the older ones are revised.
        order.append("revisão")
        return ["202605"]

    nothing = lambda *args: None  # noqa: E731
    runtime = SimpleNamespace(
        database=None,
        refresh_queue=queue,
        b3_warmup=None,
        corporate_data=SimpleNamespace(ensure_registry=nothing, ensure_indicatives=nothing, ensure_securitized=nothing),
        fund_data=SimpleNamespace(
            ensure_registry=nothing,
            ensure_recent=lambda *args: order.append("cotas recentes"),
            ensure_redemption_terms=nothing,
            ensure_fip=nothing,
            revise_open_months=revise,
        ),
        tesouro_data=SimpleNamespace(ensure=nothing),
        bank_issuers=SimpleNamespace(refresh=nothing),
        queue_daily_syncs=queue_daily_syncs,
        expect_daily_syncs=nothing,
    )
    monkeypatch.setattr(jobs, "merge_renamed_instruments", nothing)
    monkeypatch.setattr(jobs.benchmarks, "refresh", nothing)
    monkeypatch.setattr(jobs.listed_funds, "refresh", nothing)
    try:
        # Queued once with the new month, once more for the corrected one.
        assert asyncio.run(jobs.daily_round(runtime)) == 2
        assert queue.wait_idle(timeout=10)
    finally:
        queue.stop()
    assert order == ["cotas recentes", "sync 1", "revisão", "sync 1"]
    # The revision is silent: never a step on the screen.
    snapshot = queue.snapshot()
    assert jobs.REVISION not in {step["name"] for step in snapshot["steps"]}
    assert snapshot["last_completed_at"] is not None


def test_the_round_shows_from_the_first_request_before_the_first_screen(monkeypatch):
    monkeypatch.setattr(jobs, "last_round", lambda database: None)  # Never ran.
    monkeypatch.setattr(jobs.listed_funds, "refresh", lambda db: None)
    queue = RefreshQueue(lambda kind, instrument_id: None)
    nothing = lambda *args: None  # noqa: E731
    runtime = SimpleNamespace(
        database=None,
        refresh_queue=queue,
        startup_gate=asyncio.Event(),  # Never opened: no screen yet.
        corporate_data=SimpleNamespace(ensure_registry=nothing, ensure_indicatives=nothing, ensure_securitized=nothing),
        fund_data=SimpleNamespace(
            ensure_registry=nothing, ensure_recent=nothing, ensure_redemption_terms=nothing, ensure_fip=nothing
        ),
        tesouro_data=SimpleNamespace(ensure=nothing),
        bank_issuers=SimpleNamespace(refresh=nothing),
    )

    async def started():
        task = asyncio.create_task(jobs.refresh_market_data(runtime))
        await asyncio.sleep(0.05)
        snapshot = queue.snapshot()
        task.cancel()
        return snapshot

    snapshot = asyncio.run(started())
    assert snapshot["busy"] and snapshot["last_completed_at"] is None
    assert snapshot["steps"] and all(step["state"] == "waiting" for step in snapshot["steps"])


def test_a_restart_after_the_round_of_the_latest_close_does_not_run_it_again(monkeypatch):
    ended = datetime(2026, 11, 28, 21, 51, tzinfo=UTC)
    monkeypatch.setattr(jobs, "latest_query_date", lambda: date(2026, 11, 27))
    monkeypatch.setattr(
        jobs, "last_round", lambda database: SimpleNamespace(query_date=date(2026, 11, 27), completed_at=ended)
    )
    queue = RefreshQueue(lambda kind, instrument_id: None)
    gate = asyncio.Event()
    gate.set()
    runtime = SimpleNamespace(database=None, refresh_queue=queue, startup_gate=gate)
    monkeypatch.setattr(jobs, "daily_round", lambda runtime: pytest.fail("ran again"))

    async def started():
        task = asyncio.create_task(jobs.refresh_market_data(runtime))
        await asyncio.sleep(0.05)
        task.cancel()

    asyncio.run(started())
    # Nothing to download; the line says when the round ended.
    snapshot = queue.snapshot()
    assert not snapshot["busy"] and snapshot["steps"] == [] and snapshot["last_completed_at"] == ended


def test_a_round_that_ends_is_kept(client, app):
    database = app.state.database
    assert last_round(database) is None
    record_round(database, date(2026, 11, 26))
    record_round(database, date(2026, 11, 27))
    record_round(database, date(2026, 11, 27))  # Once per close.
    latest = last_round(database)
    assert latest.query_date == date(2026, 11, 27) and latest.completed_at is not None


def test_a_round_is_the_last_session_up_to_its_date():
    assert jobs.round_session(date(2026, 12, 1)) == date(2026, 12, 1)
    assert jobs.round_session(date(2026, 11, 29)) == date(2026, 11, 27)  # Sunday: Friday.
    assert jobs.round_session(date(2026, 11, 20)) == date(2026, 11, 19)  # Consciência Negra.


def test_a_round_is_kept_only_once_every_price_file_has_its_session(monkeypatch):
    """The round of 01/12 at 18:35: COTAHIST (21:00), the Tesouro and CVM
    (next day) still have 30/11. It is not kept; the polls after it ask
    only the missing files again, in silence, until the day is in."""
    session = date(2026, 12, 1)
    through = {"b3": date(2026, 11, 30), "bonds": date(2026, 11, 30), "funds": date(2026, 11, 30)}
    published = dict(through)  # What each source has out.

    def download(name):
        asked.append(name)
        through[name] = published[name]

    kept: list[date] = []
    asked: list[str] = []
    synced: list[str] = []
    polls = {"count": 0}
    monkeypatch.setattr(jobs, "latest_query_date", lambda: session)
    monkeypatch.setattr(jobs, "last_round", lambda database: None)
    monkeypatch.setattr(jobs, "record_round", lambda database, day: kept.append(day))
    monkeypatch.setattr(jobs, "merge_renamed_instruments", lambda db: None)
    monkeypatch.setattr(jobs, "b3_year", lambda runtime, year: download("b3"))

    async def daily_round(runtime, wanted):
        assert wanted == session
        return 0

    monkeypatch.setattr(jobs, "daily_round", daily_round)
    monkeypatch.setattr(jobs, "daily_sources", lambda runtime, session=None: [])

    def queue_daily_syncs(markets):
        synced.extend(market for market in ("B3", BOND_MARKET, FUND_MARKET) if markets(market))
        return 1

    queue = RefreshQueue(lambda kind, instrument_id: None)
    gate = asyncio.Event()
    gate.set()
    runtime = SimpleNamespace(
        database=None,
        refresh_queue=queue,
        startup_gate=gate,
        b3_warmup=None,
        b3_history=SimpleNamespace(through=lambda year: through["b3"]),
        tesouro_data=SimpleNamespace(
            through=lambda: through["bonds"], ensure=lambda refresh, wanted: download("bonds")
        ),
        fund_data=SimpleNamespace(
            has_quotes=lambda period: True,
            through=lambda period: through["funds"],
            ensure_recent=lambda wanted: download("funds"),
        ),
        queue_daily_syncs=queue_daily_syncs,
    )

    async def poll(seconds):
        polls["count"] += 1
        if polls["count"] == 1:
            assert kept == [] and asked == []  # The round ran; nothing kept.
            published["b3"] = session  # 21:00: B3 published.
        elif polls["count"] == 2:
            assert asked == ["b3", "bonds", "funds"] and synced == ["B3"] and kept == []
            published["bonds"] = published["funds"] = session  # Next morning.
        elif polls["count"] == 3:
            raise asyncio.CancelledError

    real_sleep = asyncio.sleep

    async def sleep(seconds):
        await poll(seconds)
        await real_sleep(0)

    monkeypatch.setattr(jobs.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(jobs.refresh_market_data(runtime))
    # The B3 file is not asked again once in; the round is kept once all are.
    assert asked == ["b3", "bonds", "funds", "bonds", "funds"]
    assert synced == ["B3", BOND_MARKET, FUND_MARKET] and kept == [session]


def test_a_new_month_without_quotas_does_not_hold_the_round():
    runtime = SimpleNamespace(
        b3_history=None,
        tesouro_data=SimpleNamespace(through=lambda: date(2026, 12, 1)),
        fund_data=SimpleNamespace(has_quotes=lambda period: False, through=lambda period: None),
    )
    assert jobs.missing_sources(runtime, date(2026, 12, 1)) == []
    runtime.fund_data = SimpleNamespace(has_quotes=lambda period: True, through=lambda period: date(2026, 11, 30))
    assert jobs.missing_sources(runtime, date(2026, 12, 1)) == [jobs.CVM_QUOTES]
