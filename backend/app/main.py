"""The FastAPI app: ``create_app`` builds the runtime, mounts the routers
and wires the lifespan. Run it with ``uvicorn app.main:create_app --factory``
so the database key is checked before any request is served."""

from __future__ import annotations

import logging

from fastapi import FastAPI

from .config import Settings
from .jobs import lifespan
from .request_guard import RequestGuard
from .routers import ROUTERS
from .runtime import Runtime
from .version import VERSION


def configure_logging() -> None:
    if logging.getLogger().handlers:
        return
    # Uvicorn configures its own loggers only: without this, what the jobs
    # and the slow requests log (INFO) never reaches the console.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore", "watchfiles"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def create_app(settings: Settings | None = None) -> FastAPI:
    configure_logging()
    runtime = Runtime(settings or Settings.from_environment())
    app = FastAPI(
        title="Cotinga API", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.runtime = runtime
    app.state.settings, app.state.database = runtime.settings, runtime.database
    app.add_middleware(RequestGuard, on_served=runtime.startup_gate.served)
    for router in ROUTERS:
        app.include_router(router)
    return app
