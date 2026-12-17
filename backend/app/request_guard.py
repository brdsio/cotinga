"""Limits applied before a request reaches the routes.

FastAPI reads and parses the whole body before authentication runs, so the
size cap has to live in front of it. Login attempts are counted in memory:
the app runs as a single local process.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

DEFAULT_BODY_LIMIT = 256 * 1024
# 60 million base64 characters of notes (see BrokerageNotesRequest) plus JSON overhead.
BROKERAGE_BODY_LIMIT = 62 * 1024 * 1024
BODY_LIMITS = {"/api/brokerage-notes": BROKERAGE_BODY_LIMIT}
TOO_LARGE = "Requisição grande demais."
# Requests slower than this are logged with their time, to find what waits.
SLOW_SECONDS = 0.5
logger = logging.getLogger(__name__)

SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
)


class RequestGuard:
    """Rejects oversized bodies, adds security headers to every response,
    logs the slow requests and tells ``on_served`` when a screen's first
    request completes (the background jobs wait for it)."""

    def __init__(self, app, on_served: Callable[[], None] | None = None) -> None:
        self.app = app
        self.on_served = on_served

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = next(
            (size for prefix, size in BODY_LIMITS.items() if scope["path"].startswith(prefix)), DEFAULT_BODY_LIMIT
        )
        started = time.perf_counter()

        async def guarded_send(message):
            if message["type"] == "http.response.start":
                present = {name for name, _ in message.get("headers", [])}
                message = {
                    **message,
                    "headers": [*message.get("headers", []), *(h for h in SECURITY_HEADERS if h[0] not in present)],
                }
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                elapsed = time.perf_counter() - started
                if elapsed >= SLOW_SECONDS:
                    logger.info("%s %s em %.2fs", scope["method"], scope["path"], elapsed)
                # A screen's data, not the login or the session check.
                if (
                    self.on_served is not None
                    and scope["path"].startswith("/api/")
                    and not scope["path"].startswith("/api/auth/")
                ):
                    self.on_served()

        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            return await JSONResponse({"detail": TOO_LARGE}, status_code=413)(scope, receive, guarded_send)
        received = 0

        async def limited_receive():
            # Chunked bodies declare no length; count what actually arrives.
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, TOO_LARGE)
            return message

        await self.app(scope, limited_receive, guarded_send)


class AttemptLimiter:
    """Blocks a key after too many failures inside a sliding window."""

    def __init__(self, max_failures: int, window_seconds: int = 15 * 60) -> None:
        self.max_failures, self.window = max_failures, window_seconds
        self._failures: dict[str, deque[float]] = {}
        self._guard = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        attempts = self._failures.setdefault(key, deque())
        while attempts and attempts[0] <= now - self.window:
            attempts.popleft()
        return attempts

    def blocked(self, key: str) -> bool:
        with self._guard:
            return len(self._recent(key, time.monotonic())) >= self.max_failures

    def failure(self, key: str) -> None:
        now = time.monotonic()
        with self._guard:
            if len(self._failures) > 10_000:  # forget keys with nothing recent
                for stale in [k for k in self._failures if not self._recent(k, now)]:
                    del self._failures[stale]
            self._recent(key, now).append(now)

    def reset(self, key: str) -> None:
        with self._guard:
            self._failures.pop(key, None)
