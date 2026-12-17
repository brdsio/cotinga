"""Portfolios, institutions, investment accounts and the positions they hold."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from .common import AssetClass, Product, SyncStateResponse, clean_label, clean_tax_id


class PortfolioItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    created_at: datetime


class PortfolioNameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = clean_label(value)
        if not cleaned:
            raise ValueError("Informe o nome do portfólio.")
        return cleaned


class InstitutionResponse(BaseModel):
    id: str
    name: str
    aliases: list[str]
    default_currency: str
    is_custom: bool
    tax_id: str | None = None


class InvestmentAccountResponse(BaseModel):
    id: int
    institution: InstitutionResponse | None
    default_currency: str
    nickname: str | None
    created_at: datetime


class PortfolioResponse(BaseModel):
    portfolios: list[PortfolioItemResponse]
    institutions: list[InstitutionResponse]
    accounts: list[InvestmentAccountResponse]


class InstitutionSelection(BaseModel):
    institution_id: str | None = Field(default=None, max_length=80)
    institution_name: str | None = Field(default=None, min_length=2, max_length=160)

    @field_validator("institution_name")
    @classmethod
    def clean_institution_name(cls, value: str | None) -> str | None:
        return clean_label(value) if value else None

    @model_validator(mode="after")
    def exactly_one_institution(self):
        if bool(self.institution_id) == bool(self.institution_name):
            raise ValueError("Informe uma instituição do catálogo ou um novo nome.")
        return self


class CreateAccountRequest(InstitutionSelection):
    default_currency: str = Field(min_length=3, max_length=3)
    nickname: str | None = Field(default=None, max_length=120)
    institution_tax_id: str | None = Field(default=None, max_length=20)

    @field_validator("institution_tax_id")
    @classmethod
    def valid_tax_id(cls, value: str | None) -> str | None:
        return clean_tax_id(value)

    @field_validator("default_currency")
    @classmethod
    def clean_currency(cls, value: str) -> str:
        if not value.isalpha():
            raise ValueError("A moeda deve usar um código de três letras.")
        return value.upper()

    @field_validator("nickname")
    @classmethod
    def clean_nickname(cls, value: str | None) -> str | None:
        return (clean_label(value) or None) if value is not None else None


class UpdateAccountRequest(BaseModel):
    institution_id: str | None = Field(default=None, max_length=80)
    institution_name: str | None = Field(default=None, min_length=2, max_length=160)
    default_currency: str | None = Field(default=None, min_length=3, max_length=3)
    nickname: str | None = Field(default=None, max_length=120)
    institution_tax_id: str | None = Field(default=None, max_length=20)

    @field_validator("institution_tax_id")
    @classmethod
    def valid_tax_id(cls, value: str | None) -> str | None:
        return clean_tax_id(value)

    @field_validator("institution_name", "nickname")
    @classmethod
    def clean_optional(cls, value: str | None) -> str | None:
        return (clean_label(value) or None) if value is not None else None

    @field_validator("default_currency")
    @classmethod
    def clean_currency(cls, value: str | None) -> str | None:
        if value is not None and not value.isalpha():
            raise ValueError("A moeda deve usar um código de três letras.")
        return value.upper() if value else None

    @model_validator(mode="after")
    def one_institution_source(self):
        if self.institution_id and self.institution_name:
            raise ValueError("Escolha uma única instituição.")
        return self


class PositionResponse(BaseModel):
    opened_on: date | None = None
    instrument_id: int
    ticker: str
    market: str
    quantity: Decimal
    acquisition_cost: Decimal
    last_close: Decimal | None
    last_trading_date: date | None
    market_value: Decimal | None
    current_price: Decimal | None = None
    current_price_time: datetime | None = None
    # When the price of the moment was last asked for (the tooltip says so).
    current_price_updated_at: datetime | None = None
    current_market_value: Decimal | None = None
    economic_result: Decimal | None = None
    realized_result: Decimal = Decimal("0")
    net_purchases: Decimal = Decimal("0")
    distributions_accounted: Decimal = Decimal("0")
    daily_change: Decimal | None = None
    daily_change_percentage: Decimal | None = None
    daily_change_date: date | None = None
    # False when money came in or went out since the previous value: there is
    # no change to show, which is not a price that failed to arrive.
    daily_change_applies: bool = True
    currency: str
    sync: SyncStateResponse
    # "equity" (B3) or "fund" (CVM): funds open their own detail page.
    asset_class: AssetClass = "equity"
    # Funds: "fund" or "pension" and the registry's full name.
    product: Product | None = None
    name: str | None = None
    # Bank titles of the same issuer, indexer and rate: the lists group them.
    group_key: str | None = None
    group_name: str | None = None
    # The title's name under its group: what sets it apart there.
    group_member_name: str | None = None


class ClosedPositionsExistResponse(BaseModel):
    exists: bool


class ClosedPositionResponse(BaseModel):
    """An instrument the investor fully sold (or bought back), with its realized result."""

    instrument_id: int
    ticker: str
    currency: str
    # First movement; totals below add up every cycle since then.
    opened_on: date
    closed_on: date
    purchases: Decimal
    sales: Decimal
    # Per unit as traded: totals (fees included) over the units bought or sold.
    average_purchase_price: Decimal | None
    average_sale_price: Decimal | None
    distributions: Decimal
    # After the taxes withheld, for funds and pension (``taxes``); listed
    # assets' income tax is paid apart, by DARF, and stays out.
    result: Decimal
    taxes: Decimal | None = None
    # Time-weighted, after ``taxes``, where the asset has it (bank-issued);
    # otherwise the screen divides the result by what opened the position.
    result_percentage: Decimal | None = None
    # Opened by a sale (a short): the percentage is over the sale, not the
    # purchase.
    short: bool = False
    asset_class: AssetClass = "equity"
    product: Product | None = None
    name: str | None = None
    # Bank titles of the same issuer, indexer and rate: the lists group them.
    group_key: str | None = None
    group_name: str | None = None
    # The title's name under its group: what sets it apart there.
    group_member_name: str | None = None


# Each asset class's segment of the API: /api/<segment>/{id}.
ApiSegment = Literal["listed", "funds", "government-bonds", "bank-securities", "corporate-debt"]


class InvestmentClassResponse(BaseModel):
    """Which class an investment is: its details page asks before loading."""

    instrument_id: int
    asset_class: AssetClass
    segment: ApiSegment


StoredMovementType = Literal[
    "buy",
    "sell",
    "subscription",
    "redemption",
    "amortization",
    "come_cotas",
    "bond_purchase",
    "bond_sale",
    "bond_coupon",
    "bank_buy",
    "bank_redeem",
    "bank_redeem_all",
    "debt_buy",
    "debt_sell",
    "debt_interest",
    "debt_amortize",
]


class MovementListItemResponse(BaseModel):
    """One movement of any class, as /api/movements lists it: the investment it
    belongs to, the day, the kind and the amounts as recorded."""

    id: int
    instrument_id: int
    asset_class: AssetClass
    segment: ApiSegment
    name: str
    movement_type: StoredMovementType
    movement_date: date
    quantity: Decimal
    unit_price: Decimal
    fees: Decimal
    gross_value: Decimal
    portfolio_id: int
    investment_account_id: int
    brokerage_note_id: int | None = None
    created_at: datetime
