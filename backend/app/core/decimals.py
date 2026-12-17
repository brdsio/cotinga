"""The precision every ledger computes in: sixty significant
digits, so quotas, unit factors and chained returns never round on the way.
Responses are cut back to twelve places (``asset_movements.tidy``)."""

from __future__ import annotations

from contextlib import contextmanager
from decimal import localcontext


@contextmanager
def financial_precision():
    with localcontext() as ctx:
        ctx.prec = 60
        yield
