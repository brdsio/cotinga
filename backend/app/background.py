"""What keeps the background work from slowing the screens down.

Everything runs in one process: the API's requests and the jobs that fetch
and store market data. Two things make a screen wait for a job:

- The GIL: a job parsing a 100 MB file or storing thousands of rows takes
  the CPU from the request. ``cpu_lane`` lets one such stretch run at a
  time, so at most one job competes with the requests; downloads stay out
  of it and run in parallel, they wait on the network, not on the CPU.
- The start-up burst: every job starts the moment the server is up, which
  is also when the first screen loads. ``StartupGate`` holds the jobs until
  the first screen has been served (or a few seconds have passed).
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

logger = logging.getLogger(__name__)

# A stretch of CPU-bound work waits at most this long for its turn; past
# that it runs anyway (the lane is a courtesy, never a deadlock).
LANE_WAIT = 30.0
_lane = threading.RLock()


def lane_acquire(what: str = "") -> tuple[str, bool, float]:
    """Take the lane for a CPU-bound stretch (``lane_release`` ends it).
    For stretches a ``with`` cannot wrap: a sync releases the lane before
    each download in the middle of it and takes it again after."""
    acquired = _lane.acquire(timeout=LANE_WAIT)
    if not acquired:
        logger.warning("Trabalho de fundo seguiu sem esperar a vez: %s", what)
    return what, acquired, time.perf_counter()


def lane_release(token: tuple[str, bool, float] | None) -> None:
    if token is None:
        return
    what, acquired, started = token
    if acquired:
        _lane.release()
    elapsed = time.perf_counter() - started
    if what and elapsed >= 1.0:
        logger.info("Trabalho de fundo: %s em %.1fs", what, elapsed)


@contextmanager
def cpu_lane(what: str = "") -> Iterator[None]:
    """Run a CPU-bound stretch of a background job, one at a time."""
    token = lane_acquire(what)
    try:
        yield
    finally:
        lane_release(token)


class StartupGate:
    """Holds the background jobs until the first screen is served.

    ``served()`` is called when a request of a screen completes; ``wait()``
    returns after that plus a short grace, or after ``timeout`` seconds
    without any request (a server nobody opens still keeps its data fresh).
    """

    def __init__(self, timeout: float = 30.0, grace: float = 5.0) -> None:
        self.timeout, self.grace = timeout, grace
        self._event: asyncio.Event | None = None
        self.opened = False

    def _ready(self) -> asyncio.Event:
        if self._event is None:
            self._event = asyncio.Event()
        return self._event

    def served(self) -> None:
        if not self.opened:
            self.opened = True
            if self._event is not None:
                self._event.set()

    async def wait(self) -> None:
        if self.timeout <= 0:
            return
        try:
            async with asyncio.timeout(self.timeout):
                await self._ready().wait()
        except TimeoutError:
            return
        await asyncio.sleep(self.grace)
