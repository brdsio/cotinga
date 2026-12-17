"""Brokerage notes (SINACOR PDFs): preview and import."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    Field,
    field_validator,
    model_validator,
)


class BrokerageNoteFile(BaseModel):
    """A brokerage note PDF, base64 encoded. The file itself is never stored."""

    name: str = Field(min_length=1, max_length=255)
    document: str = Field(min_length=1, max_length=14_000_000)
    password: str | None = Field(default=None, max_length=64)


class BrokerageNotesRequest(BaseModel):
    files: list[BrokerageNoteFile] = Field(min_length=1, max_length=60)
    # Older notes name securities only by trading name; the investor confirms
    # the ticker of each one ("ITAUSA PN N1" -> "ITSA4").
    ticker_choices: dict[str, str] = Field(default_factory=dict, max_length=500)
    # Note keys ("<broker CNPJ>:<note number>") the investor left out of the batch.
    excluded_notes: list[str] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def total_size(self):
        if sum(len(item.document) for item in self.files) > 60_000_000:
            raise ValueError("Envie no máximo 45 MB de notas por vez.")
        return self

    @field_validator("ticker_choices")
    @classmethod
    def valid_tickers(cls, value: dict[str, str]) -> dict[str, str]:
        import re

        cleaned = {}
        for key, ticker in value.items():
            ticker = ticker.strip().upper()
            if len(key) > 200 or not re.fullmatch(r"[A-Z0-9]{4}\d{1,2}", ticker):
                raise ValueError(f"Ticker inválido para “{key[:60]}”: use o código da B3, como ITSA4.")
            cleaned[key] = ticker
        return cleaned


class ImportBrokerageNotesRequest(BrokerageNotesRequest):
    portfolio_id: int
    # Note key ("<broker CNPJ>:<note number>") -> account, when the broker is ambiguous.
    account_choices: dict[str, int] = Field(default_factory=dict)
    # Confirms sales that open a short position (venda a descoberto).
    allow_short_sales: bool = False


class PlannedMovementResponse(BaseModel):
    ticker: str | None
    specification: str
    movement_type: Literal["buy", "sell"]
    quantity: Decimal
    unit_price: Decimal
    gross_value: Decimal
    fees: Decimal
    withholding_tax: Decimal
    day_trade: bool


class BrokerageNotePreviewResponse(BaseModel):
    key: str
    note_number: str
    trading_date: date
    settlement_date: date | None
    broker_name: str | None
    broker_tax_id: str | None
    institution_name: str | None
    investment_account_id: int | None
    account_status: Literal["existing", "create", "choose"]
    operations_value: Decimal | None
    costs: Decimal | None
    withholding_tax: Decimal
    net_amount: Decimal | None
    already_imported: bool
    issues: list[str]
    movements: list[PlannedMovementResponse]


class BrokerageFilePreviewResponse(BaseModel):
    name: str
    error: str | None = None
    password_required: bool = False
    notes: list[BrokerageNotePreviewResponse] = []


class TickerSuggestionResponse(BaseModel):
    ticker: str
    name: str


class UnresolvedSecurityResponse(BaseModel):
    """A security the notes name only by trading name, still without a ticker."""

    specification: str
    suggestions: list[TickerSuggestionResponse]


class TickerCheckResponse(BaseModel):
    """A ticker the investor chose for a security named by name, as B3's
    quotes know it on the note days: its name there, or why it cannot be."""

    specification: str
    ticker: str
    name: str | None = None
    problem: str | None = None


class BrokerageImportPreviewResponse(BaseModel):
    files: list[BrokerageFilePreviewResponse]
    securities: list[UnresolvedSecurityResponse] = []
    ticker_checks: list[TickerCheckResponse] = []
    # Codes printed in the notes that did not trade on the note day.
    listing_problems: list[str] = []


class BrokerageImportResponse(BaseModel):
    imported: list[str]
    skipped: list[str]
    created_accounts: list[str]
    # Instruments this import left with no units (their result moves to "closed").
    closed_positions: int = 0
