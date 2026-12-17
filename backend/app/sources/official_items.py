"""What an official document says about a distribution, before it is
stored: one item per security (``OfficialItem``), the numbers as CVM and
Fundos.NET print them and the IRRF estimated on a JCP.

Every reader of distributions (CVM, Fundos.NET, B3) builds these items;
``market.official_distributions`` stores them and turns them into events.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation


def document_number(text: str | None) -> Decimal | None:
    """A number as CVM's reports and Fundos.NET's notices print it: with a
    comma, the Brazilian format ("1.234,56"); without one, the dot is the
    decimal point (late-2022 reports print "0.0727302020")."""
    raw = re.sub(r"\s+", "", text or "")
    value = raw.replace(".", "").replace(",", ".") if "," in raw else raw
    try:
        return Decimal(value) if value else None
    except InvalidOperation:
        return None


@dataclass(frozen=True)
class OfficialItem:
    """One distribution of one security, as a document states it."""

    source: str
    reference: str  # identity across document versions ("cvm:<protocol>:<isin>")
    isin: str
    gross: Decimal
    ticker: str | None = None
    kind: str | None = None  # dividend, jcp, income; None when the document does not say
    com_date: date | None = None  # last day traded with the right
    ex_date: date | None = None
    payment: date | None = None
    approved: date | None = None
    withholding: Decimal | None = None
    version: int = 1  # higher wins among items with the same reference

    def to_json(self) -> dict:
        return {
            key: (
                format(value, "f")
                if isinstance(value, Decimal)
                else value.isoformat()
                if isinstance(value, date)
                else value
            )
            for key, value in asdict(self).items()
        }

    @classmethod
    def from_json(cls, data: dict) -> OfficialItem:
        values = dict(data)
        for key in ("gross", "withholding"):
            values[key] = Decimal(values[key]) if values.get(key) is not None else None
        for key in ("com_date", "ex_date", "payment", "approved"):
            values[key] = date.fromisoformat(values[key]) if values.get(key) else None
        return cls(**values)


JCP_RATE_CHANGE = date(2026, 1, 1)


def jcp_withholding(kind: str | None, gross: Decimal, approved: date | None, payment: date | None) -> Decimal | None:
    """Estimated IRRF of a JCP per share. The tax is due on payment or
    credit, whichever comes first, and companies credit JCP when they
    declare it: a JCP approved in 2025 and paid in 2026 is estimated at 15%.
    An estimate: the broker's statement rules."""
    known = [day for day in (approved, payment) if day]
    if kind != "jcp" or not known:
        return None
    return gross * (Decimal("0.175") if min(known) >= JCP_RATE_CHANGE else Decimal("0.15"))
