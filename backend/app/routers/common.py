"""How the services' failures become HTTP answers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from ..listed.ledger import ShortSaleRequired


def unprocessable(exc: ValueError) -> HTTPException:
    """A sale below zero asks the client to confirm a short sale instead of failing."""
    if isinstance(exc, ShortSaleRequired):
        detail = {"code": "short_sale_required", "message": str(exc)}
        if exc.available is not None:
            detail["available"] = format(exc.available.normalize(), "f")
        return HTTPException(422, detail)
    return HTTPException(422, str(exc))


class DomainErrors:
    """One asset class's failures as HTTP: its not-found error is 404, its
    conflict 409, and any other ``ValueError`` 422 with the message."""

    def __init__(self, not_found: type[Exception], conflict: type[Exception]) -> None:
        self.not_found, self.conflict = not_found, conflict
        self.failures = (not_found, conflict, ValueError)

    def http(self, exc: Exception) -> HTTPException:
        if isinstance(exc, self.not_found):
            return HTTPException(404, str(exc))
        if isinstance(exc, self.conflict):
            return HTTPException(409, str(exc))
        return HTTPException(422, str(exc))

    @contextmanager
    def translated(self) -> Iterator[None]:
        """``with errors.translated(): return service(...)``."""
        try:
            yield
        except self.failures as exc:
            raise self.http(exc) from exc
