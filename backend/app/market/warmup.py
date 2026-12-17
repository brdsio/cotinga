"""Fetch B3's yearly quotes in the background, from the server start.

The order serves what is needed first: the current year, the years of the
investors' trades, then every year back to WARM_FROM. A year a screen asks
for (the trade form picked a date) jumps the queue. One year at a time: each
download is 10 to 90 MB, and the cache is about 5 MB per year in Parquet.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import date

from sqlmodel import select

from ..background import cpu_lane
from ..database import Database
from ..models import ListedSecurityYear, Movement
from ..sources.b3_history import B3History
from .listed_securities import ensure_catalog

logger = logging.getLogger(__name__)
WARM_FROM = 2010
RETRY_SECONDS = 600.0


class B3Warmup:
    def __init__(
        self,
        database: Database,
        history: B3History,
        since: int = WARM_FROM,
        today: Callable[[], date] = date.today,
        on_year: Callable[[], None] | None = None,
    ):
        self.database, self.history, self.since, self.today = database, history, since, today
        self.on_year = on_year  # After each year: ticker changes it linked.
        self._urgent: list[int] = []
        self._order: list[int] = []
        self._failed: dict[int, float] = {}
        self._wake = threading.Condition()
        self._stop = False
        self._thread: threading.Thread | None = None

    def plan(self) -> list[int]:
        """Current year, the trades' years (newest first), then back to `since`."""
        current = self.today().year
        with self.database.session() as db:
            traded = {
                day.year for day in db.exec(select(Movement.movement_date).where(Movement.deleted_at.is_(None))).all()
            }
        order = [current] + sorted((year for year in traded if year < current), reverse=True)
        order += [year for year in range(current - 1, self.since - 1, -1) if year not in order]
        return order

    def start(self) -> None:
        """Start the thread; nothing on a second call."""
        with self._wake:
            if self._thread is not None:
                return
            self._order = self.plan()
            self._thread = threading.Thread(target=self._run, name="b3-warmup", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._wake:
            self._stop = True
            self._wake.notify_all()

    def request(self, year: int) -> None:
        """A screen needs this year now: next in line."""
        with self._wake:
            if year in self._urgent:
                self._urgent.remove(year)
            self._urgent.insert(0, year)
            self._failed.pop(year, None)
            self._wake.notify_all()

    def refresh(self) -> None:
        """After B3's daily publication: the current year again."""
        self.request(self.today().year)

    def next_year(self, now: float) -> int | None:
        with self._wake:
            if self._urgent:
                return self._urgent.pop(0)
        # A cached year may still be missing from this database's catalog (a
        # new database next to an existing cache): without it, ticker changes
        # across that year are not linked.
        with self.database.session() as db:
            merged = set(db.exec(select(ListedSecurityYear.year)).all())
        for year in self._order:
            if (not self.history.cached(year) or year not in merged) and now >= self._failed.get(year, 0.0):
                return year
        return None

    def run_once(self, now: float) -> bool:
        """Fetch one year; False when there is nothing left to do."""
        year = self.next_year(now)
        if year is None:
            return False
        try:
            with self.database.session() as db:
                # The current year too: in January it has no file yet, and
                # asking again at once would hold every other year.
                if not ensure_catalog(db, self.history, {year}):
                    self._failed[year] = now + RETRY_SECONDS
            if self.on_year is not None:
                with cpu_lane(f"códigos renomeados após o ano {year} da B3"):
                    self.on_year()
        except Exception:  # A failing year never stops the others.
            logger.exception("Falha ao preparar as séries históricas da B3 de %s", year)
            self._failed[year] = now + RETRY_SECONDS
        return True

    def _run(self) -> None:
        import time

        while True:
            with self._wake:
                if self._stop:
                    return
            if not self.run_once(time.monotonic()):
                with self._wake:
                    if not self._stop and not self._urgent:
                        self._wake.wait(timeout=RETRY_SECONDS)
