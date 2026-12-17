"""Background queue of official distribution documents.

Only documents that matter are fetched: the reports of the companies whose
securities someone holds (from shortly before the first trade), the income
notices of the funds held and B3's page of each company held. One request
every 2 seconds per source; a refusal from CVM's RAD pauses its source for
10 minutes. Every document is stored before it is applied, so nothing is
fetched twice.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from pathlib import Path

import httpx
from sqlmodel import Session, func, select

from ..background import cpu_lane
from ..database import Database
from ..models import Instrument, Movement, SourceDocument, utc_now
from ..sources.b3_cash_dividends import fetch_company
from ..sources.b3_history import B3History
from ..sources.cvm_distributions import (
    FIRST_REPORT,
    USER_AGENT,
    Blocked,
    CvmOpenData,
    ReportEntry,
    fetch_report,
    parse_report,
    rad_client,
)
from ..sources.fnet_distributions import FundNotice, fetch_notice, notices, parse_notice
from .instrument_classification import BDR_TYPES, FUND_TYPES
from .listed_securities import ticker_chain
from .official_distributions import instrument_isins, reparse_documents, store_company, store_document

logger = logging.getLogger(__name__)
# A distribution approved shortly before a purchase may still be owed to it.
LOOKBACK = timedelta(days=120)
IDLE = 900.0
# A step that failed (a network error, the database busy) tries again soon.
RETRY = 60.0
# B3's company pages: each company's distributions again once a day.
CASH_REFRESH = timedelta(days=1)


class OfficialDocumentsWorker:
    def __init__(
        self,
        database: Database,
        directory: Path,
        *,
        client: httpx.Client | None = None,
        history: B3History | None = None,
        cvm_pace: float = 2.0,
        fnet_pace: float = 2.0,
        cash_pace: float = 2.0,
        blocked_pause: float = 600.0,
        clock: Callable[[], float] = time.monotonic,
        today: Callable[[], date] = date.today,
        open_data: CvmOpenData | None = None,
    ):
        self.database = database
        self.client = client or httpx.Client(timeout=90, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        # RAD's PDFs need a browser's fingerprint; a test client serves them too.
        self.rad = client or rad_client()
        self.open_data = open_data or CvmOpenData(directory, self.client)
        self.history = history
        self.pace = {"cvm": cvm_pace, "fnet": fnet_pace, "b3cash": cash_pace}
        self.blocked_pause = blocked_pause
        self.clock, self.today = clock, today
        self.ready_at = {"cvm": 0.0, "fnet": 0.0, "b3cash": 0.0}
        self._unlisted: dict[str, date] = {}  # companies B3 does not list, as of a day
        self._listings: dict[str, tuple[date, list[FundNotice]]] = {}
        self._idle: set[str] = set()
        self._reread_done = False
        # Documents still to fetch per source and instrument, for the screen.
        self._pending: dict[str, dict[int, int]] = {"cvm": {}, "fnet": {}, "b3cash": {}}
        # New trades each source has yet to look at (no document known yet).
        self._expected: dict[str, set[int]] = {"cvm": set(), "fnet": set()}
        # Set by the app: ends the queue's sleep when wake() is called.
        self.on_wake: Callable[[], None] | None = None

    @property
    def pending(self) -> dict[int, int]:
        """Documents still to fetch per instrument, every source together."""
        total: dict[int, int] = defaultdict(int)
        for counts in self._pending.values():
            for instrument_id, count in counts.items():
                total[instrument_id] += count
        return {key: value for key, value in total.items() if value}

    @property
    def checking(self) -> set[int]:
        """Instruments with new trades some source has not looked at yet."""
        return set().union(*self._expected.values())

    # --- What is held --------------------------------------------------------

    def _held(self, db: Session) -> list[tuple[Instrument, date, set[str]]]:
        rows = db.exec(
            select(Movement.instrument_id, func.min(Movement.movement_date))
            .where(Movement.deleted_at.is_(None))
            .group_by(Movement.instrument_id)
        ).all()
        held = []
        for instrument_id, first in rows:
            instrument = db.get(Instrument, instrument_id)
            if instrument is not None and instrument.market == "B3":
                held.append((instrument, first, instrument_isins(db, instrument)))
        return held

    def _apply(self, instrument_ids: set[int]) -> None:
        from .data import _instrument_lock, apply_official_documents, reconcile_credits, session_calendar

        for instrument_id in sorted(instrument_ids):
            lock = _instrument_lock(instrument_id)
            if not lock.acquire(timeout=120):
                continue  # A long sync: the next sync applies the stored document.
            try:
                with self.database.session() as db:
                    instrument = db.get(Instrument, instrument_id)
                    if instrument is None:
                        continue
                    calendar = session_calendar(self.history) if self.history is not None else None
                    if apply_official_documents(db, instrument, calendar):
                        db.flush()
                        reconcile_credits(db, instrument_id, force=True)
                    db.commit()
            finally:
                lock.release()

    # --- CVM reports ---------------------------------------------------------

    def cvm_pending(self, db: Session) -> list[tuple[ReportEntry, set[int]]]:
        # Companies only: funds and BDRs file no Relatório de Proventos.
        held = [
            (i, first, isins) for i, first, isins in self._held(db) if i.instrument_type not in FUND_TYPES | BDR_TYPES
        ]
        if not held:
            return []
        tickers = {code[1:] for _, _, isins in held for code in isins if code.startswith("@")}
        companies = self.open_data.companies(tickers)
        since: dict[str, date] = {}
        owners: dict[str, set[int]] = defaultdict(set)
        for instrument, first, isins in held:
            for code in (code[1:] for code in isins if code.startswith("@")):
                cnpj = companies.get(code)
                if cnpj:
                    since[cnpj] = min(since.get(cnpj, first - LOOKBACK), first - LOOKBACK)
                    owners[cnpj].add(instrument.id)
        if not since:
            return []
        stored = set(db.exec(select(SourceDocument.document_key).where(SourceDocument.source == "cvm_report")).all())
        entries = self.open_data.reports(set(since), max(FIRST_REPORT, min(since.values())))
        return [
            (entry, owners[entry.cnpj])
            for entry in entries
            if entry.reference_date >= since[entry.cnpj] and entry.key not in stored
        ]

    def _cvm_step(self) -> bool:
        seen = set(self._expected["cvm"])
        with self.database.session() as db:
            pending = self.cvm_pending(db)
        self._expected["cvm"] = self._expected["cvm"] - seen
        counts: dict[int, int] = {}
        for _, owners in pending:
            for instrument_id in owners:
                counts[instrument_id] = counts.get(instrument_id, 0) + 1
        self._pending["cvm"] = counts
        if not pending:
            return False
        entry, owners = pending[0]
        try:
            document = fetch_report(self.rad, entry)
        except Blocked as error:
            logger.warning("CVM recusou o download de %s; pausa de %ss: %s", entry.key, self.blocked_pause, error)
            self.ready_at["cvm"] = self.clock() + self.blocked_pause
            return True
        except httpx.HTTPError as error:
            logger.warning("Falha ao baixar %s: %s", entry.key, error)
            self.ready_at["cvm"] = self.clock() + self.pace["cvm"] * 3
            return True
        self.ready_at["cvm"] = self.clock() + self.pace["cvm"]
        try:
            items, status, error_text = parse_report(document), "parsed", None
        except Exception as error:  # A malformed report is kept for consultation, not retried.
            items, status, error_text = [], "unreadable", str(error)[:500]
        with self.database.session() as db:
            store_document(
                db,
                key=entry.key,
                source="cvm_report",
                url=entry.url,
                content=document,
                content_type="application/pdf",
                items=items,
                issuer=entry.cnpj,
                reference_date=entry.reference_date,
                status=status,
                error=error_text,
            )
            db.commit()
        self._apply(owners)
        return True

    # --- Fundos.NET notices --------------------------------------------------

    def _fnet_step(self) -> bool:
        with self.database.session() as db:
            # Any security not known to be something else: the CVM report of
            # real estate funds is local, and only funds are in it.
            held = [
                (i, first, isins)
                for i, first, isins in self._held(db)
                if i.instrument_type not in {"STOCK", "ETF"} | BDR_TYPES
            ]
            stored = set(
                db.exec(select(SourceDocument.document_key).where(SourceDocument.source == "fnet_notice")).all()
            )
        if not held:
            self._pending["fnet"], self._expected["fnet"] = {}, set()
            return False
        isins = {code for _, _, codes in held for code in codes if not code.startswith("@")}
        funds = self.open_data.funds(isins, min(first for _, first, _ in held).year)
        held = [entry for entry in held if any(code in funds for code in entry[2])]
        fund_ids = {instrument.id for instrument, _, _ in held}
        self._pending["fnet"] = {key: value for key, value in self._pending["fnet"].items() if key in fund_ids}
        # A fund has no CVM report to look for; what is no fund, no notice.
        self._expected["cvm"] = self._expected["cvm"] - fund_ids
        self._expected["fnet"] = self._expected["fnet"] & fund_ids
        self._classify_funds([instrument.id for instrument, _, _ in held])
        today = self.today()
        for instrument, first, codes in held:
            for cnpj in sorted({funds[code] for code in codes if code in funds}):
                listing = self._listings.get(cnpj)
                if listing is None or listing[0] != today:
                    try:
                        found = notices(self.client, cnpj, first - LOOKBACK, today)
                    except (httpx.HTTPError, ValueError) as error:
                        logger.warning("Fundos.NET indisponível para %s: %s", cnpj, error)
                        self.ready_at["fnet"] = self.clock() + self.pace["fnet"] * 30
                        return True
                    self._listings[cnpj] = (today, found)
                    self.ready_at["fnet"] = self.clock() + self.pace["fnet"]
                    return True
                pending = [notice for notice in listing[1] if notice.status != "IC" and notice.key not in stored]
                self._pending["fnet"][instrument.id] = len(pending)
                self._expected["fnet"] = self._expected["fnet"] - {instrument.id}
                if not pending:
                    continue
                notice = pending[0]
                try:
                    document = fetch_notice(self.client, notice)
                except httpx.HTTPError as error:
                    logger.warning("Falha ao baixar %s: %s", notice.key, error)
                    self.ready_at["fnet"] = self.clock() + self.pace["fnet"] * 30
                    return True
                self.ready_at["fnet"] = self.clock() + self.pace["fnet"]
                try:
                    items, status, error_text = parse_notice(document, notice), "parsed", None
                except Exception as error:
                    items, status, error_text = [], "unreadable", str(error)[:500]
                with self.database.session() as db:
                    store_document(
                        db,
                        key=notice.key,
                        source="fnet_notice",
                        url=notice.url,
                        content=document,
                        content_type="application/xml",
                        items=items,
                        issuer=cnpj,
                        reference_date=notice.delivered.date(),
                        status=status,
                        error=error_text,
                    )
                    db.commit()
                self._apply({instrument.id})
                return True
        return False

    def _classify_funds(self, instrument_ids: list[int]) -> None:
        """A security in CVM's real estate fund reports is a FII."""
        with self.database.session() as db:
            for instrument_id in instrument_ids:
                instrument = db.get(Instrument, instrument_id)
                if instrument.instrument_type in (None, "UNKNOWN") and instrument.classification_source != "manual":
                    instrument.instrument_type, instrument.classification_source = "FII", "cvm"
                    instrument.classification_updated_at = utc_now()
                    db.add(instrument)
            db.commit()

    # --- B3 company pages ----------------------------------------------------

    def _cash_step(self) -> bool:
        """One company's cash distributions, when not refreshed today."""
        today = self.today()
        with self.database.session() as db:
            owners: dict[str, set[int]] = defaultdict(set)
            for instrument, _, _ in self._held(db):
                if instrument.instrument_type in FUND_TYPES | BDR_TYPES:
                    continue
                chain = ticker_chain(db, instrument.ticker)
                # B3 lists the company under its current code.
                current = chain[-1].ticker if chain else instrument.ticker
                owners[current[:4]].add(instrument.id)
            fetched = dict(
                db.exec(
                    select(SourceDocument.document_key, SourceDocument.fetched_at).where(
                        SourceDocument.source == "b3_cash"
                    )
                ).all()
            )
        now = utc_now()
        due = [
            issuer
            for issuer in sorted(owners)
            if self._unlisted.get(issuer) != today
            and ((last := fetched.get(f"b3_cash:{issuer}")) is None or now - last >= CASH_REFRESH)
        ]
        self._pending["b3cash"] = {instrument_id: 1 for issuer in due for instrument_id in owners[issuer]}
        for issuer in due:
            try:
                content = fetch_company(self.client, issuer)
            except (httpx.HTTPError, ValueError) as error:
                logger.warning("Proventos da B3 indisponíveis para %s: %s", issuer, error)
                self.ready_at["b3cash"] = self.clock() + RETRY
                return True
            self.ready_at["b3cash"] = self.clock() + self.pace["b3cash"]
            if content is None:
                self._unlisted[issuer] = today
                for instrument_id in owners[issuer]:
                    self._pending["b3cash"].pop(instrument_id, None)
                return True
            with self.database.session() as db:
                store_company(db, issuer, content, today)
                db.commit()
            for instrument_id in owners[issuer]:
                self._pending["b3cash"].pop(instrument_id, None)
            self._apply(owners[issuer])
            return True
        return False

    # --- Loop ---------------------------------------------------------------

    def expect(self, instrument_ids: Iterable[int]) -> None:
        """New trades: checked until each source looks again (the screen
        keeps saying so after the sync), without counting documents."""
        for name in self._expected:
            self._expected[name] = self._expected[name] | set(instrument_ids)

    def wake(self, instrument_ids: Iterable[int] = ()) -> None:
        """New trades: look for their documents now, within each pace."""
        self.expect(instrument_ids)
        for name in self._idle:  # A pause after a refusal is kept.
            self.ready_at[name] = min(self.ready_at[name], self.clock())
        self._idle.clear()
        self._listings.clear()  # An earlier trade may widen a fund's period.
        if self.on_wake is not None:
            self.on_wake()  # The queue may be sleeping through an idle pause.

    def _reread(self) -> None:
        """Once per start: the stored copies older readers read, read again
        by the current ones (nothing when the readers did not change)."""
        self._reread_done = True
        with cpu_lane("releitura dos documentos guardados"), self.database.session() as db:
            changed = reparse_documents(db)
            db.commit()
            held = self._held(db)
        affected = {instrument.id for instrument, _, codes in held if codes & changed}
        if affected:
            self._apply(affected)

    def step(self) -> float:
        """Fetch at most one document per source; seconds until the next step."""
        if not self._reread_done:
            try:
                self._reread()
            except Exception:
                logger.exception("Falha ao reler os documentos guardados")
        for name, work in (("cvm", self._cvm_step), ("fnet", self._fnet_step), ("b3cash", self._cash_step)):
            if self.clock() >= self.ready_at[name]:
                try:
                    if work():
                        self._idle.discard(name)
                    else:  # Nothing pending: look again later (or on wake).
                        self.ready_at[name] = self.clock() + IDLE
                        self._idle.add(name)
                except Exception:  # One source failing never stops the others.
                    logger.exception("Falha na fila de documentos oficiais (%s)", name)
                    self.ready_at[name] = self.clock() + RETRY
        return max(1.0, min(self.ready_at.values()) - self.clock())
