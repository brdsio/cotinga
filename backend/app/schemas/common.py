"""What every domain's schemas share: the vocabularies the screens switch
on, the serializers and the bases of the movement and sync answers."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    PlainSerializer,
)

# The vocabularies the screens switch on. A value outside them is a bug on
# the server, caught here, not a surprise in the browser.
SyncStatus = Literal["pending", "syncing", "ready", "error"]


SyncStage = Literal["history", "official_prices", "verification", "notices", "fund_quotes", "bond_prices"]


AssetClass = Literal["equity", "fund", "government_bond", "private_credit", "corporate_bond", "securitized_credit"]


# What a position is, inside its class: a fund or pension plan, a deposit
# (CDB, RDB) or security (LCI, LCA...), a debenture or a certificate.
Product = Literal["fund", "pension", "deposit", "security", "DEB", "CRI", "CRA"]


FundRegime = Literal["long_term", "short_term", "equity", "regressive", "progressive"]


PensionPlan = Literal["PGBL", "VGBL"]


BankProduct = Literal["CDB", "RDB", "LCI", "LCA", "LCD", "LC"]


CorporateProduct = Literal["DEB", "CRI", "CRA"]


Indexer = Literal["prefixado", "cdi", "cdi_spread", "ipca"]


def clean_label(value: str) -> str:
    return " ".join(value.split())


def clean_tax_id(value: str | None) -> str | None:
    """Accept a CNPJ with or without punctuation; store its 14 digits."""
    if value is None:
        return None
    digits = "".join(char for char in value if char.isdigit())
    if not digits and not value.strip():
        return None
    if len(digits) != 14 or len(set(digits)) == 1:
        raise ValueError("Informe um CNPJ com 14 dígitos.")
    numbers = [int(char) for char in digits]
    for size in (12, 13):
        weights = list(range(size - 7, 1, -1)) + list(range(9, 1, -1))
        remainder = sum(n * w for n, w in zip(numbers, weights, strict=False)) % 11
        if numbers[size] != (0 if remainder < 2 else 11 - remainder):
            raise ValueError("CNPJ inválido: confira os dígitos verificadores.")
    return digits


class MessageResponse(BaseModel):
    message: str


class MovementResponseBase(BaseModel):
    """What every asset class says about one movement; each adds its own fields."""

    id: int
    instrument_id: int
    portfolio_id: int
    investment_account_id: int
    movement_date: date
    withholding_tax: Decimal = Decimal("0")
    iof: Decimal = Decimal("0")
    # What was paid or received, after fees and the taxes withheld.
    net_amount: Decimal
    version: int
    created_at: datetime


class SyncStateResponse(BaseModel):
    status: SyncStatus
    covered_from: date | None = None
    covered_through: date | None = None
    last_error: str | None = None
    last_success_at: datetime | None = None
    stage: SyncStage | None = None
    stage_detail: str | None = None
    progress_done: int | None = None
    progress_total: int | None = None


def _plain(value: Decimal) -> str:
    """The exact value without trailing zeros: full-precision sums carry dozens."""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


# Same value in JSON, a fraction of the size: thousands of points per load.
PlainDecimal = Annotated[Decimal, PlainSerializer(_plain, return_type=str, when_used="json")]
