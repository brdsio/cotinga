"""What the app holds for its whole life: the settings, the database, the
market data sources and the machinery that keeps them fresh (the update
queue, B3's warm-up, the official documents worker).

Built once by ``create_app`` and reached from the routes through
``dependencies.AppRuntime``; the background jobs in ``jobs`` drive it.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date, datetime

import httpx
from fastapi import BackgroundTasks
from sqlmodel import Session, select

from .background import StartupGate
from .brokerage_notes.security_names import B3Registry
from .config import Settings
from .database import Database
from .investments.positions import held_instruments
from .investments.status import data_status
from .investments.sync import configure_bond_data, configure_corporate_data, configure_fund_data, synchronize_own_source
from .listed.analytics import review_credits
from .market.calendar import closed_weekdays
from .market.data import (
    configure_b3_history,
    configure_credit_reviewer,
    queue_sync,
    refresh_quote,
    synchronize_instrument,
)
from .market.instrument_merge import merge_renamed_instruments
from .market.listed_securities import check_traded, note_suggestions, years_since
from .market.official_worker import OfficialDocumentsWorker
from .market.quantity_events import refresh_for_import
from .market.refresh_queue import RefreshQueue
from .market.warmup import B3Warmup
from .models import (
    BANK_MARKET,
    BOND_MARKET,
    DEBENTURE_MARKET,
    FUND_MARKET,
    OWN_SOURCE_MARKETS,
    SECURITIZED_MARKET,
    Instrument,
    MarketDataSync,
)
from .request_guard import AttemptLimiter
from .schemas import (
    MarketDataActivityResponse,
    MarketDataStatusResponse,
    RefreshFailureResponse,
    RefreshGroupResponse,
    RefreshQueuedResponse,
    RefreshQueueResponse,
    RefreshRunningResponse,
    RefreshStepResponse,
)
from .sources import b3
from .sources.b3_cash_dividends import fetch_company
from .sources.b3_history import B3History, B3HistoryUnavailable
from .sources.bank_issuers import BankIssuers
from .sources.corporate_data import CorporateData
from .sources.cvm_fip import FipData
from .sources.cvm_funds import FundData
from .sources.github_releases import LatestRelease
from .sources.tesouro_direto import TesouroData
from .sources.yahoo import YahooFinanceClient

logger = logging.getLogger(__name__)

# The daily syncs waiting together run class by class: the Treasury's
# prices, the funds (CVM's months), what reads B3's COTAHIST years (None:
# every market not named here), then the debentures and the CRI and CRA.
SYNC_ORDER = (BOND_MARKET, FUND_MARKET, None, DEBENTURE_MARKET, SECURITIZED_MARKET)


def sync_rank(market: str) -> int:
    return SYNC_ORDER.index(market if market in SYNC_ORDER else None)


class Runtime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.sync_enabled = settings.market_data_sync_enabled
        self.database = Database(settings)
        data_dir = settings.database_path.parent

        # The background jobs wait for the first screen before starting.
        self.startup_gate = StartupGate(timeout=settings.startup_wait_seconds)
        # The update queue (started with the sync); B3's closed days by year,
        # for the quote of the minute.
        self.refresh_queue = RefreshQueue(self.run_queued)
        self.closed_days: dict[int, tuple[float, set[date]]] = {}
        # Syncs this process already has on their way, and the last attempt
        # seen of each one asked by another process (the MCP server).
        self.scheduled: set[int] = set()
        self.picked_up: dict[int, datetime | None] = {}
        # Failed logins in 15 minutes, per e-mail and per client address.
        self.login_by_email, self.login_by_client = AttemptLimiter(10), AttemptLimiter(30)

        # Official B3 daily quotes: listed codes, ticker changes and closes.
        self.b3_history: B3History | None = B3History(data_dir / "b3_history") if self.sync_enabled else None
        configure_b3_history(self.b3_history)
        # The listed class books the investors' distributions after a sync.
        configure_credit_reviewer(review_credits)
        # CVM's fund registry and daily quotas, and the FIPs' reports
        # (downloads only with the sync on).
        self.fund_data = FundData(data_dir / "cvm_funds", fip=FipData(data_dir / "cvm_fip"))
        configure_fund_data(self.fund_data, self.sync_enabled)
        # Tesouro Direto's prices, coupons and maturities (Tesouro Transparente).
        self.tesouro_data = TesouroData(data_dir / "tesouro_direto")
        configure_bond_data(self.tesouro_data, self.sync_enabled)
        # Banking issuers and their conglomerates, quarter by quarter (IF.data).
        self.bank_issuers = BankIssuers(data_dir / "bcb_ifdata")
        # Debentures (SND, ANBIMA), CRI and CRA (CVM).
        self.corporate_data = CorporateData(data_dir / "corporate_debt")
        configure_corporate_data(self.corporate_data, self.sync_enabled)

        self.b3_warmup: B3Warmup | None = (
            B3Warmup(self.database, self.b3_history, on_year=self.merge_and_sync if self.sync_enabled else None)
            if self.b3_history is not None
            else None
        )
        self.official_documents: OfficialDocumentsWorker | None = (
            OfficialDocumentsWorker(self.database, data_dir / "cvm", history=self.b3_history)
            if self.sync_enabled
            else None
        )
        # Ticker suggestions for notes that name securities only by trading name.
        self.suggest_tickers: Callable[[str], list] = B3Registry().suggest if self.sync_enabled else (lambda _: [])
        self.quantity_events = self.import_quantity_events if self.sync_enabled else None
        # GitHub's latest release, asked in the background (jobs.check_updates).
        self.latest_release: LatestRelease | None = LatestRelease() if settings.update_check_enabled else None

    # --- Syncing one instrument ------------------------------------------------

    def run_queued(self, kind: str, instrument_id: int) -> None:
        """One item of the update queue, in its thread."""
        if kind == "quote":
            refresh_quote(self.database, instrument_id)
        else:
            self.sync_instrument(instrument_id)

    def own_source(self, db: Session, instrument_id: int) -> bool:
        """Funds (CVM) and Tesouro Direto bonds take prices from their own
        public files: no B3 codes to merge, no official documents."""
        instrument = db.get(Instrument, instrument_id)
        return instrument is not None and instrument.market in OWN_SOURCE_MARKETS

    def sync_instrument(self, instrument_id: int, *args) -> None:
        """Sync, then look for the official documents of what was traded. A
        code that changed is first merged into the current one. Funds only
        take their quotas from CVM."""
        self.scheduled.discard(instrument_id)  # It is running: no longer only asked for.
        with self.database.session() as db:
            own = self.own_source(db, instrument_id)
        if own:
            synchronize_own_source(self.database, instrument_id)
            return
        instrument_id = merge_renamed_instruments(self.database, [instrument_id]).get(instrument_id, instrument_id)
        worker = self.official_documents
        synchronize_instrument(self.database, instrument_id, *args)
        if worker is not None:
            worker.wake([instrument_id])

    def schedule_sync(self, background: BackgroundTasks, db: Session, instrument_id: int, *args) -> None:
        """Sync after the response: the screen sees the record at once."""
        self.scheduled.add(instrument_id)
        queue_sync(db, instrument_id)
        if self.own_source(db, instrument_id):
            background.add_task(self.sync_instrument, instrument_id)
            return
        if self.official_documents is not None:
            # From the upload on, the documents count as on their way too: the
            # screen keeps its notice from the prices to the last document.
            self.official_documents.expect([instrument_id])
        background.add_task(self.sync_instrument, instrument_id, *args)

    def queue_external_syncs(self) -> int:
        """Queue the syncs another process asked for: the MCP server records
        a movement and leaves the instrument "pending". One that stays so
        without a new attempt is not asked again. Returns how many."""
        with self.database.session() as db:
            asked = {
                instrument_id: attempt
                for instrument_id, attempt in db.exec(
                    select(MarketDataSync.instrument_id, MarketDataSync.last_attempt_at)
                    .join(Instrument, Instrument.id == MarketDataSync.instrument_id)
                    .where(MarketDataSync.status == "pending", Instrument.market != BANK_MARKET)
                ).all()
                if instrument_id not in self.scheduled
                and not (instrument_id in self.picked_up and self.picked_up[instrument_id] == attempt)
            }
            if not asked:
                return 0
            held = held_instruments(db)
            listed = [instrument_id for instrument_id in asked if not self.own_source(db, instrument_id)]
        self.picked_up.update(asked)
        if listed and self.official_documents is not None:
            self.official_documents.expect(listed)
        return self.refresh_queue.enqueue(
            (instrument_id, "sync", "open" if instrument_id in held else "closed") for instrument_id in asked
        )

    def merge_and_sync(self) -> None:
        """A year of B3 quotes may link old codes to new ones."""
        for target in sorted(set(merge_renamed_instruments(self.database).values())):
            self.sync_instrument(target)

    def queue_daily_syncs(self, markets: Callable[[str], bool] | None = None) -> int:
        """Every instrument but the bank titles (marked to the curve, nothing
        to fetch), held ones first; only the ``markets`` whose files are in
        when given. Returns how many were queued."""
        with self.database.session() as db:
            markets_by_id, held = self._daily_instruments(db, markets)
            if not markets_by_id:
                return 0
            for instrument_id in markets_by_id:
                queue_sync(db, instrument_id)
        return self.refresh_queue.enqueue(
            ((instrument_id, "sync", "open" if instrument_id in held else "closed") for instrument_id in markets_by_id),
            rank=lambda instrument_id: sync_rank(markets_by_id[instrument_id]),
        )

    def expect_daily_syncs(self, markets: Callable[[str], bool]) -> None:
        """The round's syncs of the ``markets`` whose files are still on
        their way, announced to the screen; ``queue_daily_syncs`` queues
        them once the files are in."""
        with self.database.session() as db:
            markets_by_id, held = self._daily_instruments(db, markets)
        self.refresh_queue.expect(
            ((instrument_id, "open" if instrument_id in held else "closed") for instrument_id in markets_by_id),
            rank=lambda instrument_id: sync_rank(markets_by_id[instrument_id]),
        )

    @staticmethod
    def _daily_instruments(db: Session, markets: Callable[[str], bool] | None) -> tuple[dict[int, str], set[int]]:
        """The round's instruments by market (the bank titles aside) and the held ones."""
        markets_by_id = {
            instrument_id: market
            for instrument_id, market in db.exec(
                select(Instrument.id, Instrument.market).where(Instrument.market != BANK_MARKET)
            ).all()
            if markets is None or markets(market)
        }
        return markets_by_id, held_instruments(db) if markets_by_id else set()

    # --- B3's official history ---------------------------------------------------

    def check_listing(self, db: Session, ticker: str, day: date) -> str:
        """Refuse a code that did not trade on that day, from the official
        history already cached: "ok", or "pending" when B3's year is still
        being fetched (the sync checks the trade right after)."""
        if self.b3_history is None:
            return "ok"
        status = check_traded(db, self.b3_history, ticker.upper(), day, download=False)
        if status == "pending":
            self.prefetch(day.year)
        return status

    def prefetch(self, year: int) -> None:
        """A screen needs B3's quotes from this year to today: the missing
        years jump the warm-up queue, the screen's year first."""
        history = self.b3_history
        if history is None or self.b3_warmup is None:
            return
        for missing in reversed([y for y in years_since(history, year) if not history.cached(y)]):
            self.b3_warmup.request(missing)
        self.b3_warmup.start()  # Now, if the gate still holds it.

    def official_suggestions(self, db: Session, key: str, days: set[date]) -> list[tuple[str, str]]:
        """(code, name) pairs the official quotes suggest for a security
        named by name; none when B3's history is off or unavailable."""
        if self.b3_history is None:
            return []
        try:
            return note_suggestions(db, self.b3_history, key, days)
        except B3HistoryUnavailable:
            return []

    def import_quantity_events(self, db: Session, instrument_id: int) -> bool:
        """An imported sale seems to exceed holdings: the instrument's splits
        and bonuses from B3's quotes, B3's company page and Yahoo."""
        instrument = db.get(Instrument, instrument_id)
        if instrument is None:
            return False
        with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": b3.USER_AGENT}) as client:
            return refresh_for_import(
                db,
                instrument,
                history=self.b3_history,
                company_page=lambda issuer: fetch_company(client, issuer),
                yahoo=lambda market, ticker, since: list(
                    YahooFinanceClient().fetch(market, ticker, since, date.today()).events
                ),
            )

    def is_session(self, day: date) -> bool:
        """Whether B3 had (or has) a session on a weekday: no quote moves on a holiday."""
        cached = self.closed_days.get(day.year)
        if cached is None or cached[0] + 3600 < time.monotonic():
            cached = (time.monotonic(), set(closed_weekdays(day.year, self.b3_history)[1]))
            self.closed_days[day.year] = cached
        return day not in cached[1]

    # --- What the screens ask about the sync ---------------------------------------

    def data_status(self, db: Session, user_id: int) -> list[dict]:
        """What the sync is doing for each instrument the investor holds."""
        worker = self.official_documents
        return data_status(
            db,
            user_id,
            worker.pending if worker is not None else {},
            worker.checking if worker is not None else set(),
        )

    def activity(self, db: Session, user_id: int) -> MarketDataActivityResponse:
        """The update queue and each instrument's sync, for the status line of Investimentos."""
        instruments = self.data_status(db, user_id)
        tickers = {item["instrument_id"]: item["ticker"] for item in instruments}
        snapshot = self.refresh_queue.snapshot(only=set(tickers))
        running = snapshot["running"]
        return MarketDataActivityResponse(
            queue=RefreshQueueResponse(
                busy=snapshot["busy"],
                running=RefreshRunningResponse(
                    instrument_id=running["instrument_id"],
                    ticker=tickers.get(running["instrument_id"], ""),
                    kind=running["kind"],
                    group=running["group"],
                )
                if running
                else None,
                groups={
                    name: RefreshGroupResponse(
                        **counts
                        | {
                            "queued": [
                                RefreshQueuedResponse(instrument_id=instrument_id, ticker=tickers[instrument_id])
                                for instrument_id in counts["queued"]
                            ]
                        }
                    )
                    for name, counts in snapshot["groups"].items()
                },
                failures=[
                    RefreshFailureResponse(
                        instrument_id=instrument_id, ticker=tickers.get(instrument_id, ""), message=message
                    )
                    for instrument_id, message in snapshot["failures"].items()
                ],
                started_at=snapshot["started_at"],
                last_completed_at=snapshot["last_completed_at"],
                steps=[RefreshStepResponse(**step) for step in snapshot["steps"]],
            ),
            instruments=[MarketDataStatusResponse(**item) for item in instruments],
        )
