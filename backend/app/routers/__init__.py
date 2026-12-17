"""The API, one router per domain. ``create_app`` includes them in order."""

from __future__ import annotations

from . import (
    auth,
    bank_securities,
    brokerage_notes,
    corporate_debt,
    funds,
    government_bonds,
    listed,
    market,
    portfolio,
    reports,
    version,
)

ROUTERS = (
    auth.router,
    portfolio.router,
    listed.router,
    brokerage_notes.router,
    market.router,
    reports.router,
    funds.router,
    government_bonds.router,
    bank_securities.router,
    corporate_debt.router,
    version.router,
)
