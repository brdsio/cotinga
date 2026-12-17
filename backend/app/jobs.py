"""The background work of a running app: the daily market data refresh, the
official documents queue, B3's warm-up and the check for a new version. ``lifespan`` starts them with the
app and stops them with it; every job waits for the first screen
(``StartupGate``) before touching the network."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from datetime import date, timedelta

from fastapi import FastAPI

from .investments import evolution
from .market import benchmarks, listed_funds
from .market.calendar import B3
from .market.data import latest_query_date
from .market.instrument_merge import merge_renamed_instruments
from .market.listed_securities import ensure_catalog
from .market.rounds import last_round, record_round
from .models import BOND_MARKET, DEBENTURE_MARKET, FUND_MARKET, SECURITIZED_MARKET
from .runtime import OWN_SOURCE_MARKETS, Runtime
from .sources.public_data import seed as seed_public_data

logger = logging.getLogger(__name__)

REFRESH_POLL_SECONDS = 900
DOCUMENTS_RETRY_SECONDS = 900
DOCUMENTS_IDLE_SECONDS = 3600
UPDATE_CHECK_SECONDS = 6 * 3600
EXTERNAL_SYNC_SECONDS = 10
RECENT_QUOTES = "cotas recentes da CVM"
REVISION = "cotas anteriores da CVM"
# The sources a round waits for: the day's prices of each must be in.
COTAHIST, TESOURO, CVM_QUOTES = "COTAHIST da B3", "preços do Tesouro Direto", "cotas da CVM"


async def step(name: str, work: Callable, *args) -> bool:
    """One start-up or daily job, timed in the log; a failure never stops
    the next one. False when it failed."""
    started = time.perf_counter()
    try:
        await asyncio.to_thread(work, *args)
        failed = False
    except Exception:
        logger.exception("Falha em %s", name)
        failed = True
    logger.info("Dados de mercado: %s em %.1fs", name, time.perf_counter() - started)
    return not failed


def round_session(due: date) -> date:
    """The session whose prices a round brings: the latest one up to its
    date (a weekend or a holiday falls back to the one before)."""
    while not B3.is_session(due):
        due -= timedelta(days=1)
    return due


def missing_sources(runtime: Runtime, session: date) -> list[str]:
    """The daily price files still without the round's session."""
    missing = []
    if runtime.b3_history is not None and (runtime.b3_history.through(session.year) or date.min) < session:
        missing.append(COTAHIST)
    if (runtime.tesouro_data.through() or date.min) < session:
        missing.append(TESOURO)
    # A month whose file has no quotas yet (its first days) holds nothing:
    # the round asks for it once, the catch-up never.
    period = f"{session:%Y%m}"
    if runtime.fund_data.has_quotes(period) and (runtime.fund_data.through(period) or date.min) < session:
        missing.append(CVM_QUOTES)
    return missing


def daily_sources(
    runtime: Runtime, session: date | None = None
) -> list[tuple[Callable[[str], bool] | None, list[tuple[str, Callable, tuple]]]]:
    """The day's downloads, one chain per source, and the markets each chain
    lets into the queue when it ends (None: the files no sync waits for).
    Each price file is downloaded again while it lacks the ``session``."""
    db = runtime.database
    corporate = runtime.corporate_data
    return [
        # B3 and Yahoo: each sync reads the COTAHIST year itself (the warm-up
        # fetches the day's publication meanwhile); only the ticker changes
        # B3 linked since go before.
        (
            lambda market: market not in OWN_SOURCE_MARKETS,
            [("códigos renomeados", merge_renamed_instruments, (db,))],
        ),
        (
            lambda market: market == FUND_MARKET,
            [
                ("cadastro de fundos da CVM", runtime.fund_data.ensure_registry, ()),
                # The months where the new quotas land; the older ones CVM
                # still corrects wait for the end of the round (REVISION).
                (RECENT_QUOTES, runtime.fund_data.ensure_recent, (session,)),
                ("prazos de resgate da CVM", runtime.fund_data.ensure_redemption_terms, ()),  # Weekly.
                # Private equity funds: a quota every four months.
                ("informes de FIP da CVM", runtime.fund_data.ensure_fip, ()),
            ],
        ),
        (lambda market: market == BOND_MARKET, [(TESOURO, runtime.tesouro_data.ensure, (True, session))]),
        (
            lambda market: market in (DEBENTURE_MARKET, SECURITIZED_MARKET),
            [
                ("cadastro de debêntures do SND", corporate.ensure_registry, ()),
                ("preços indicativos de debêntures da ANBIMA", corporate.ensure_indicatives, ()),
                ("informes de CRI e CRA da CVM", corporate.ensure_securitized, ()),
            ],
        ),
        (None, [("índices de referência", benchmarks.refresh, (db,))]),
        # Which ETFs are of fixed income (taxed as such, not in the DARF).
        (None, [("listas de ETF da B3", listed_funds.refresh, (db,))]),
        # Bank titles are marked to the curve: the registry names issuers.
        (None, [("cadastro de instituições do Banco Central", runtime.bank_issuers.refresh, ())]),
    ]


async def daily_round(runtime: Runtime, session: date | None = None) -> int:
    """What is missing first: every source downloads at once and each
    market goes into the queue as soon as its files are in, so the first
    prices come while the slow downloads go on. Once those prices are in,
    the older months CVM still corrects are downloaded again, and the funds
    synced once more when any changed. The screen sees every download from
    the start."""
    queue = runtime.refresh_queue
    sources = daily_sources(runtime, session)
    queue.plan(name for _, chain in sources for name, _, _ in chain)
    # Everything the round will update is listed from the start, the
    # markets still waiting for their files after the queued ones.
    lets_in = [markets for markets, _ in sources if markets is not None]
    await asyncio.to_thread(runtime.expect_daily_syncs, lambda market: any(markets(market) for markets in lets_in))
    if runtime.b3_warmup is not None:
        runtime.b3_warmup.refresh()  # The day's COTAHIST, in its own thread.

    async def run(markets: Callable[[str], bool] | None, chain: list[tuple[str, Callable, tuple]]) -> int:
        queued = 0
        for index, (name, work, args) in enumerate(chain):
            queue.step_started(name)
            ok = await step(name, work, *args)
            if index == len(chain) - 1 and markets is not None:
                # Queued before the step ends, so the round never looks
                # complete in between. A failed download still lets its
                # market in: the files at hand are used.
                queued = await asyncio.to_thread(runtime.queue_daily_syncs, markets)
            queue.step_finished(name, failed=not ok)
        return queued

    queued = sum(await asyncio.gather(*(run(markets, chain) for markets, chain in sources)))
    # In silence: the round is complete on the screen; only a correction
    # that changes a quota brings the funds back to the queue (and the line).
    await asyncio.to_thread(queue.wait_drained)
    changed: list[str] = []
    await step(REVISION, lambda: changed.extend(runtime.fund_data.revise_open_months()))
    if changed:
        logger.info("Cotas corrigidas pela CVM em %s: fundos sincronizados de novo", ", ".join(changed))
        queued += await asyncio.to_thread(runtime.queue_daily_syncs, lambda market: market == FUND_MARKET)
    return queued


def b3_year(runtime: Runtime, year: int) -> None:
    """The year's COTAHIST, downloaded once B3 may have published it, and
    its codes in the catalog."""
    with runtime.database.session() as db:
        ensure_catalog(db, runtime.b3_history, {year})


async def catch_up(runtime: Runtime, session: date, missing: list[str]) -> int:
    """After the round, in silence (no steps on the screen): the price
    files still without its session, downloaded again once their source may
    have it (B3 publishes at 21:00, CVM and the Tesouro the next day), and
    their markets synced when the new prices are in."""
    queued = 0
    retries: list[tuple[str, Callable, Callable, tuple, Callable[[str], bool]]] = [
        (
            COTAHIST,
            lambda: runtime.b3_history.through(session.year),
            b3_year,
            (runtime, session.year),
            lambda market: market not in OWN_SOURCE_MARKETS,
        ),
        (TESOURO, runtime.tesouro_data.through, runtime.tesouro_data.ensure, (True, session), _only(BOND_MARKET)),
        (
            CVM_QUOTES,
            lambda: runtime.fund_data.through(f"{session:%Y%m}"),
            runtime.fund_data.ensure_recent,
            (session,),
            _only(FUND_MARKET),
        ),
    ]
    for name, through, work, args, markets in retries:
        if name not in missing:
            continue
        before = await asyncio.to_thread(through)
        await step(name, work, *args)
        if await asyncio.to_thread(through) != before:
            if name == COTAHIST:
                await step("códigos renomeados", merge_renamed_instruments, runtime.database)
            queued += await asyncio.to_thread(runtime.queue_daily_syncs, markets)
    return queued


def _only(market: str) -> Callable[[str], bool]:
    return lambda candidate: candidate == market


async def refresh_market_data(runtime: Runtime) -> None:
    """Startup catch-up plus one local run after each B3 close. A round is
    kept only once COTAHIST, the Tesouro and CVM have its session; until
    then the missing files are asked again every poll (``catch_up``). A
    round kept for the latest close is not run again on a restart."""
    previous = await asyncio.to_thread(last_round, runtime.database)
    last_run = previous.query_date if previous else None
    if previous is not None:
        runtime.refresh_queue.restore_completed(previous.completed_at)
    if last_run != latest_query_date():
        # Due: the screen says so from its first request ("Baixando
        # dados"), while the downloads wait for that screen.
        runtime.refresh_queue.plan(name for _, chain in daily_sources(runtime) for name, _, _ in chain)
    await runtime.startup_gate.wait()  # The first screen first.
    pending: date | None = None  # A round run but not kept: files still missing its session.
    while True:
        # The latest session whose close is known (18:30 in São Paulo).
        due = latest_query_date()
        session = round_session(due)
        if last_run != due:
            started = time.perf_counter()
            queued = await daily_round(runtime, session)
            await asyncio.to_thread(runtime.refresh_queue.wait_idle)
            logger.info(
                "Dados de mercado: %s ativos sincronizados; rodada de %.0fs", queued, time.perf_counter() - started
            )
            last_run, pending = due, due
        elif pending == due and await catch_up(
            runtime, session, await asyncio.to_thread(missing_sources, runtime, session)
        ):
            await asyncio.to_thread(runtime.refresh_queue.wait_idle)
        if pending == due:
            missing = await asyncio.to_thread(missing_sources, runtime, session)
            if missing:
                logger.info("Dados de mercado: %s ainda sem o pregão de %s", ", ".join(missing), session)
            else:
                await asyncio.to_thread(record_round, runtime.database, due)
                pending = None
        await asyncio.sleep(REFRESH_POLL_SECONDS)


async def official_documents(runtime: Runtime) -> None:
    """CVM reports and Fundos.NET notices of what is held, one at a time."""
    await runtime.startup_gate.wait()
    loop, woken = asyncio.get_running_loop(), asyncio.Event()
    while True:
        worker = runtime.official_documents
        if worker is not None:
            # New trades end an idle pause (wake() runs in a sync's thread).
            worker.on_wake = lambda: loop.call_soon_threadsafe(woken.set)
        try:
            delay = await asyncio.to_thread(worker.step) if worker is not None else DOCUMENTS_IDLE_SECONDS
        except Exception:
            logger.exception("Falha na fila de documentos oficiais")
            delay = DOCUMENTS_RETRY_SECONDS
        try:
            async with asyncio.timeout(delay):
                await woken.wait()
        except TimeoutError:
            pass
        woken.clear()


async def external_syncs(runtime: Runtime) -> None:
    """What the MCP server recorded, in its own process, gets its prices."""
    await runtime.startup_gate.wait()
    while True:
        try:
            await asyncio.to_thread(runtime.queue_external_syncs)
        except Exception:
            logger.exception("Falha ao buscar sincronizações pedidas por outro processo")
        await asyncio.sleep(EXTERNAL_SYNC_SECONDS)


async def warm_up(runtime: Runtime) -> None:
    """B3's years from 2010 on, before anyone needs them. A screen that asks
    for a year (``Runtime.prefetch``) starts the thread at once."""
    await runtime.startup_gate.wait()
    if runtime.b3_warmup is not None:
        runtime.b3_warmup.start()


async def check_updates(runtime: Runtime) -> None:
    """GitHub's latest release, every six hours, for the menu's notice."""
    await runtime.startup_gate.wait()
    while runtime.latest_release is not None:
        await asyncio.to_thread(runtime.latest_release.refresh)
        await asyncio.sleep(UPDATE_CHECK_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    runtime: Runtime = app.state.runtime
    runtime.database.initialize()
    evolution.forget_evolution()
    if runtime.sync_enabled:
        # Closed years kept in the repository: a new installation starts with them.
        copied = await asyncio.to_thread(seed_public_data, runtime.settings.database_path.parent)
        if copied:
            logger.info("Dados públicos copiados do repositório: %s arquivos", copied)
    # The jobs wait for the first screen (StartupGate): the registry is the
    # first step of the daily refresh, the warm-up a task of its own.
    tasks = (
        [
            asyncio.create_task(refresh_market_data(runtime)),
            asyncio.create_task(official_documents(runtime)),
            asyncio.create_task(warm_up(runtime)),
            asyncio.create_task(external_syncs(runtime)),
        ]
        if runtime.sync_enabled
        else []
    )
    if runtime.latest_release is not None:
        tasks.append(asyncio.create_task(check_updates(runtime)))
    if runtime.sync_enabled:
        runtime.refresh_queue.start()
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        runtime.refresh_queue.stop()
        if runtime.b3_warmup is not None:
            runtime.b3_warmup.stop()
        runtime.database.dispose()
