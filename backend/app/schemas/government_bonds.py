"""Tesouro Direto bonds."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    Field,
    field_validator,
    model_validator,
)

from .common import MovementResponseBase
from .history import HistoryResponse
from .portfolio import PositionResponse


class BondHolding(BaseModel):
    """Where bonds of a type are held: a sale comes from one of them."""

    portfolio_id: int
    investment_account_id: int


class BondSearchItem(BaseModel):
    code: str
    name: str
    bond_type: str
    maturity: date
    indexer: str
    # Pays before maturity: semiannual coupons, or monthly installments.
    coupons: bool
    installments: bool
    # Educa+ and Renda+: the year the monthly income starts (the name's year).
    income_year: int | None = None
    # Still in the Treasury's latest prices.
    active: bool
    first_day: date | None = None
    last_day: date | None = None
    holdings: list[BondHolding] = []


class BondSearchResponse(BaseModel):
    # False while the Treasury's prices were never downloaded.
    ready: bool
    items: list[BondSearchItem]


class BondQuoteResponse(BaseModel):
    code: str
    quote_date: date
    buy_price: Decimal | None = None
    sell_price: Decimal | None = None
    buy_rate: Decimal | None = None
    sell_rate: Decimal | None = None
    # The price a purchase (buy) or a sale (sell) of that day takes.
    suggested_price: str | None = None


class BondAvailableResponse(BaseModel):
    """Bonds a sale on that day can take, in its portfolio and platform."""

    quantity: Decimal
    price: Decimal | None = None
    quote_date: date | None = None
    value: Decimal | None = None
    # Estimated withholding of the sale asked, at its price.
    tax: Decimal | None = None
    iof: Decimal | None = None
    custody: Decimal | None = None
    matured_on: date | None = None


class BondMovementInput(BaseModel):
    portfolio_id: int
    investment_account_id: int
    code: str = Field(min_length=10, max_length=24)
    # purchase, sale, or a coupon the Treasury's file lacks (typed from the statement).
    movement_type: Literal["purchase", "sale", "coupon"]
    movement_date: date
    unit_price: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=2)
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    sell_all: bool = False
    # Costs of a purchase; on a sale, B3's custody fee withheld.
    fees: Decimal = Field(default=Decimal("0"), ge=0, max_digits=24, decimal_places=2)
    withholding_tax: Decimal = Field(default=Decimal("0"), ge=0, max_digits=24, decimal_places=2)
    iof: Decimal = Field(default=Decimal("0"), ge=0, max_digits=24, decimal_places=2)

    @field_validator("movement_date")
    @classmethod
    def not_in_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("A data da operação não pode estar no futuro.")
        return value

    @model_validator(mode="after")
    def amount_or_quantity(self):
        if self.movement_type != "sale" and self.sell_all:
            raise ValueError("Vender tudo só vale para vendas.")
        if not self.sell_all and self.amount is None and self.quantity is None:
            raise ValueError("Informe o valor ou a quantidade de títulos.")
        return self


class CreateBondMovementRequest(BondMovementInput):
    submission_id: UUID


class UpdateBondMovementRequest(BondMovementInput):
    version: int = Field(ge=1)


class BondMovementResponse(MovementResponseBase):
    code: str
    movement_type: Literal["purchase", "sale", "coupon"]
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    fees: Decimal = Decimal("0")


class BondEventResponse(BaseModel):
    """A payment of the Treasury or a semiannual custody charge, per portfolio and platform."""

    kind: Literal["coupon", "installment", "maturity", "custody"]
    date: date
    portfolio_id: int
    investment_account_id: int
    quantity: Decimal
    unit_value: Decimal
    gross: Decimal
    cost: Decimal
    tax: Decimal
    custody: Decimal
    net: Decimal
    # tesouro, computed (Prefixado's fixed coupon), user (typed), estimated.
    source: str
    # The typed coupon this event came from: edited or deleted as a movement.
    movement_id: int | None = None


class BondMissingPayment(BaseModel):
    """A payment due while bonds were held, with no amount known yet."""

    kind: Literal["coupon", "installment"]
    date: date
    portfolio_id: int
    investment_account_id: int
    quantity: Decimal


class BondLotResponse(BaseModel):
    """A purchase still held."""

    movement_id: int
    portfolio_id: int
    investment_account_id: int
    date: date
    price: Decimal
    amount: Decimal
    bought_quantity: Decimal
    quantity: Decimal
    cost: Decimal
    days: int
    received: Decimal
    market_value: Decimal | None = None
    gain: Decimal | None = None
    gain_percentage: Decimal | None = None
    rate: Decimal | None = None
    rate_bracket: str | None = None
    tax: Decimal | None = None
    iof: Decimal | None = None
    custody: Decimal | None = None
    net_value: Decimal | None = None


class BondSummaryResponse(BaseModel):
    quantity: Decimal
    cost: Decimal
    price: Decimal | None = None
    price_date: date | None = None
    market_value: Decimal | None = None
    unrealized: Decimal | None = None
    realized: Decimal
    # Before income tax and custody fee, coupons and installments included.
    result: Decimal | None = None
    # Time-weighted (the Resumo's quota of this investment alone), before and
    # after the tax the redemptions made final.
    result_percentage: Decimal | None = None
    net_result_percentage: Decimal | None = None
    # Estimates of selling everything at the last price.
    tax: Decimal | None = None
    iof: Decimal | None = None
    custody: Decimal | None = None
    net_value: Decimal | None = None
    income: Decimal
    purchases: Decimal
    proceeds: Decimal
    # Withheld so far: IR and IOF, and B3's custody fee.
    taxes_paid: Decimal
    custody_paid: Decimal


class GovernmentBondDetailsResponse(BaseModel):
    instrument_id: int
    code: str
    name: str
    bond_type: str
    maturity: date
    indexer: str
    coupons: bool
    installments: bool
    active: bool
    first_day: date | None = None
    last_day: date | None = None
    currency: str = "BRL"
    position: PositionResponse | None = None
    movements: list[BondMovementResponse]
    events: list[BondEventResponse]
    lots: list[BondLotResponse]
    summary: BondSummaryResponse
    missing: list[BondMissingPayment] = []
    matured_on: date | None = None
    # The same shape as an investment's history, for the same charts.
    history: HistoryResponse
    portfolio_id: int | None = None
    investment_account_id: int | None = None
    limitations: list[str] = []
