"""One queue for what updates market data in the background.

Everything that fetches prices (the quote of the minute, the daily full
sync of every instrument) goes through here, one instrument at a time, so
the screen can say what is being updated and what still waits:

- What is held (``open``) goes before what was sold (``closed``): the wallet
  is what the investor is looking at.
- Inside a group, a quote (``quote``: the price of the moment) goes before
  a full sync (``sync``: history, official closes, documents).
- Then the ``rank`` the caller gives (the class: the small files' first),
  and last the order of arrival.

The queue keeps the round's progress per group (done, total, failed) and
the last failure of each instrument, for the status line of Investimentos.
"""

from __future__ import annotations

import heapq
import logging
import threading
import time
from collections.abc import Callable, Iterable
from datetime import datetime

from ..models import utc_now

logger = logging.getLogger(__name__)

GROUPS = ("open", "closed")
KINDS = ("quote", "sync")

# After the last of what is held, a short pause before what was sold: the
# screen reloads the wallet without the next syncs competing for the process.
GROUP_PAUSE = 5.0

# What the screen is told when a quote fails: never where it came from.
QUOTE_FAILED = "Não foi possível atualizar a cotação."


class RefreshFailure(RuntimeError):
    """A failure whose message the screen can show."""


class RefreshQueue:
    def __init__(self, run: Callable[[str, int], None], group_pause: float | None = None) -> None:
        self._run = run
        self._group_pause = GROUP_PAUSE if group_pause is None else group_pause
        self._closed_after = 0.0  # time.monotonic() before which what was sold waits
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._idle = threading.Condition(self._lock)
        # (group rank, kind rank, caller's rank, sequence, instrument, kind, group)
        self._heap: list[tuple[int, int, int, int, int, str, str]] = []
        self._waiting: dict[tuple[int, str], tuple[int, str]] = {}  # (instrument, kind) -> (sequence, group)
        self._cancelled: set[int] = set()  # sequences superseded by a fuller item
        self._sequence = 0
        self._running: dict | None = None
        # The round: every item since the queue was last empty, per group,
        # with its latest state (waiting, running, done, failed) and kind.
        self._round: dict[str, dict[int, tuple[str, str]]] = {group: {} for group in GROUPS}
        self._round_started_at: datetime | None = None
        self._last_completed_at: datetime | None = None
        # Each group ends on its own: what is held is up to date while what
        # was sold still runs. ``_group_pending`` holds the groups with work
        # of the round not over yet.
        self._group_completed_at: dict[str, datetime | None] = dict.fromkeys(GROUPS)
        self._group_pending: set[str] = set()
        # The round's syncs still waiting for their files, announced so the
        # screen lists them from the start: instrument -> (group, rank).
        self._expected: dict[int, tuple[str, int]] = {}
        self._failures: dict[int, str] = {}
        # The round's downloads (the day's public files), by name, in the
        # order planned: waiting, running, done or failed. While one is not
        # over, the round stays open: its counters go on and it is not complete.
        self._steps: dict[str, str] = {}
        self._thread: threading.Thread | None = None
        self._stopped = False

    # Scheduling ---------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            return
        self._stopped = False
        self._thread = threading.Thread(target=self._work, name="refresh-queue", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            self._wake.notify_all()
            self._idle.notify_all()  # Whoever waits for the round: the server is leaving.
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    @property
    def started(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def enqueue(self, items: Iterable[tuple[int, str, str]], rank: Callable[[int], int] | None = None) -> int:
        """Items as (instrument_id, kind, group); ``rank`` orders an
        instrument inside its group and kind (lower first). An instrument already
        waiting for the same kind is not queued twice; a sync replaces a
        waiting quote of the same instrument (it fetches the quote too), and
        a quote is not queued behind a waiting sync. Returns how many were
        added."""
        added = 0
        with self._lock:
            for instrument_id, kind, group in items:
                if kind not in KINDS or group not in GROUPS:
                    raise ValueError(f"Item inválido na fila: {kind}/{group}")
                if (instrument_id, kind) in self._waiting:
                    continue
                if kind == "quote":
                    if (instrument_id, "sync") in self._waiting:
                        continue
                    if self._running is not None and self._running["instrument_id"] == instrument_id:
                        continue  # Being fetched this moment.
                else:
                    self._expected.pop(instrument_id, None)  # Its files are in.
                    superseded = self._waiting.pop((instrument_id, "quote"), None)
                    if superseded is not None:
                        sequence, old_group = superseded
                        self._cancelled.add(sequence)
                        self._round[old_group].pop(instrument_id, None)
                if self._idle_now():
                    self._new_round()
                self._sequence += 1
                heapq.heappush(
                    self._heap,
                    (
                        GROUPS.index(group),
                        KINDS.index(kind),
                        rank(instrument_id) if rank is not None else 0,
                        self._sequence,
                        instrument_id,
                        kind,
                        group,
                    ),
                )
                self._waiting[(instrument_id, kind)] = (self._sequence, group)
                self._round[group][instrument_id] = ("waiting", kind)
                self._group_pending.add(group)
                added += 1
            if added:
                self._wake.notify()
        return added

    def expect(self, items: Iterable[tuple[int, str]], rank: Callable[[int], int] | None = None) -> None:
        """Announce the round's syncs that wait for their files, as
        (instrument_id, group): the screen lists them after the queued ones
        (by ``rank``) until they are queued or the downloads end. Nothing
        runs for them here."""
        with self._lock:
            for instrument_id, group in items:
                if group not in GROUPS:
                    raise ValueError(f"Grupo inválido na fila: {group}")
                if (instrument_id, "sync") in self._waiting:
                    continue
                self._expected[instrument_id] = (group, rank(instrument_id) if rank is not None else 0)

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Block until nothing waits, runs or downloads (True), or the timeout passes."""
        with self._lock:
            return self._idle.wait_for(lambda: self._stopped or self._idle_now(), timeout)

    def wait_drained(self, timeout: float | None = None) -> bool:
        """Block until nothing waits or runs in the queue, downloads aside
        (True), or the timeout passes."""
        with self._lock:
            return self._idle.wait_for(lambda: self._stopped or (not self._heap and self._running is None), timeout)

    # The round's downloads ------------------------------------------------
    def plan(self, steps: Iterable[str]) -> None:
        """Open a round with these downloads, all waiting: the screen lists
        them from the start, before any instrument is queued."""
        with self._lock:
            if self._idle_now():
                self._new_round()
            self._steps = dict.fromkeys(steps, "waiting")
            # Every group waits for the downloads, even with nothing queued.
            self._group_pending.update(GROUPS)

    def restore_completed(self, at: datetime) -> None:
        """When the last round ended before this process: the screen says so."""
        with self._lock:
            if self._last_completed_at is None:
                self._last_completed_at = at
            for group in GROUPS:
                if self._group_completed_at[group] is None:
                    self._group_completed_at[group] = at

    def step_started(self, name: str) -> None:
        with self._lock:
            self._steps[name] = "running"

    def step_finished(self, name: str, failed: bool = False) -> None:
        with self._lock:
            self._steps[name] = "failed" if failed else "done"
            self._settle()

    def _preparing(self) -> bool:
        return any(state in ("waiting", "running") for state in self._steps.values())

    def _idle_now(self) -> bool:
        return not self._heap and self._running is None and not self._preparing()

    def _new_round(self) -> None:
        """The counters start over (under the lock)."""
        self._round = {name: {} for name in GROUPS}
        self._round_started_at = utc_now()
        self._steps = {}
        self._expected = {}

    def _settle(self) -> None:
        """The round is complete once nothing waits, runs or downloads, and
        a group once nothing of its own waits or runs, the downloads over
        (under the lock)."""
        now = utc_now()
        if not self._preparing():
            if self._expected:
                # An announced holding may have disappeared during the download.
                self._expected.clear()
                self._wake.notify()
            busy = {group for _, group in self._waiting.values()}
            if self._running is not None:
                busy.add(self._running["group"])
            for group in self._group_pending - busy:
                self._group_completed_at[group] = now
            self._group_pending &= busy
        if self._idle_now():
            self._last_completed_at = now
            self._idle.notify_all()

    # State --------------------------------------------------------------
    def snapshot(self, only: set[int] | None = None) -> dict:
        """What the queue is doing, counted over ``only`` (an investor's
        instruments) when given."""
        with self._lock:
            keep = (lambda instrument_id: True) if only is None else (lambda instrument_id: instrument_id in only)
            groups = {}
            for group in GROUPS:
                items = [
                    (state, kind) for instrument_id, (state, kind) in self._round[group].items() if keep(instrument_id)
                ]
                # The counts are of the full syncs: the quote of the minute
                # is not announced, only its arrival matters (quotes_pending).
                states = [state for state, kind in items if kind == "sync"]
                # Who waits for a full sync, in the order they will run.
                queued = [
                    instrument_id
                    for _, _, _, sequence, instrument_id, kind, item_group in sorted(self._heap)
                    if item_group == group
                    and kind == "sync"
                    and sequence not in self._cancelled
                    and keep(instrument_id)
                ]
                # Then who waits for its files, in the order they will run.
                queued += [
                    instrument_id
                    for instrument_id, (item_group, _) in sorted(
                        self._expected.items(), key=lambda item: (item[1][1], item[0])
                    )
                    if item_group == group and keep(instrument_id)
                ]
                groups[group] = {
                    "total": len(states),
                    "done": sum(1 for state in states if state in ("done", "failed")),
                    "failed": sum(1 for state in states if state == "failed"),
                    "waiting": sum(1 for state in states if state == "waiting"),
                    "quotes_pending": any(state in ("waiting", "running") and kind == "quote" for state, kind in items),
                    "queued": queued,
                    "completed_at": self._group_completed_at[group],
                }
            running = (
                dict(self._running) if self._running is not None and keep(self._running["instrument_id"]) else None
            )
            return {
                "running": running,
                "groups": groups,
                "failures": {
                    instrument_id: message for instrument_id, message in self._failures.items() if keep(instrument_id)
                },
                "started_at": self._round_started_at,
                "last_completed_at": self._last_completed_at,
                "steps": [{"name": name, "state": state} for name, state in self._steps.items()],
                # Busy for whoever asks: something of theirs runs or waits,
                # or the day's files, which everyone's prices wait for.
                "busy": running is not None
                or self._preparing()
                or any(counts["waiting"] or counts["quotes_pending"] for counts in groups.values()),
            }

    # The worker ---------------------------------------------------------
    def _next(self) -> tuple[int, str, str] | None:
        """Take the next live item under the lock, or retry after a wait."""
        while self._heap and self._heap[0][3] in self._cancelled:
            self._cancelled.remove(heapq.heappop(self._heap)[3])
        if not self._heap:
            return None
        if self._heap[0][-1] == "closed":
            if any(group == "open" for group, _ in self._expected.values()):
                self._wake.wait()
                return None
            pause = self._closed_after - time.monotonic()
            if pause > 0:
                self._wake.wait(timeout=pause)
                return None
        _, _, _, _, instrument_id, kind, group = heapq.heappop(self._heap)
        self._waiting.pop((instrument_id, kind), None)
        return instrument_id, kind, group

    def _work(self) -> None:
        while True:
            with self._lock:
                self._wake.wait_for(lambda: self._stopped or bool(self._heap))
                if self._stopped:
                    return
                item = self._next()
                if item is None:
                    continue
                instrument_id, kind, group = item
                self._running = {"instrument_id": instrument_id, "kind": kind, "group": group, "started_at": utc_now()}
                self._round[group][instrument_id] = ("running", kind)
            failure: str | None = None
            try:
                self._run(kind, instrument_id)
            except RefreshFailure as exc:
                failure = str(exc)
            except Exception:
                logger.exception("Falha na fila de atualização: %s do instrumento %s", kind, instrument_id)
                failure = QUOTE_FAILED
            with self._lock:
                self._running = None
                self._round[group][instrument_id] = ("failed" if failure else "done", kind)
                if group == "open":
                    self._closed_after = time.monotonic() + self._group_pause
                if failure:
                    self._failures[instrument_id] = failure
                else:
                    self._failures.pop(instrument_id, None)
                self._idle.notify_all()  # Whoever waits for the queue to drain.
                self._settle()
