"""Investment funds and pension plans (CVM)."""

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

from .common import FundRegime, MovementResponseBase, PensionPlan
from .history import HistoryResponse
from .portfolio import PositionResponse

FundProduct = Literal["fund", "pension"]


class FundHolding(BaseModel):
    """Where quotas of a fund are held: a redemption comes from one of them."""

    portfolio_id: int
    investment_account_id: int
    pension_plan: Literal["PGBL", "VGBL"] | None = None
    tax_regime: FundRegime | None = None


class FundSearchItem(BaseModel):
    key: str
    cnpj: str
    subclass: str | None = None
    name: str
    full_name: str
    fund_name: str | None = None
    classification: str | None = None
    anbima_classification: str | None = None
    status: str | None = None
    # "FIP": a quota every four months; the form takes any day and quota.
    fund_type: str | None = None
    active: bool
    pension: bool
    come_cotas: bool
    # Only in a search of the funds held.
    holdings: list[FundHolding] = []


class FundSearchResponse(BaseModel):
    # False while CVM's registry was never downloaded.
    ready: bool
    items: list[FundSearchItem]


class FundQuoteResponse(BaseModel):
    key: str
    quote_date: date
    quota: Decimal
    suggested_quota: str


class FundAvailableResponse(BaseModel):
    """Quotas a redemption on that day can take, in its plan and platform."""

    quantity: Decimal
    quota: Decimal | None = None
    quote_date: date | None = None
    value: Decimal | None = None
    # Estimated withholding of the redemption asked, at its quota.
    tax: Decimal | None = None
    iof: Decimal | None = None


class FundMovementInput(BaseModel):
    portfolio_id: int
    investment_account_id: int
    product: FundProduct
    fund_key: str = Field(min_length=14, max_length=40)
    movement_type: Literal["subscription", "redemption"]
    movement_date: date
    # The quota of the day, and either the amount (gross, for a redemption)
    # or the quotas. A full redemption takes every quota held then.
    quota: Decimal = Field(gt=0, max_digits=30, decimal_places=12)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=2)
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=30, decimal_places=12)
    redeem_all: bool = False
    tax_regime: FundRegime | None = None
    pension_plan: Literal["PGBL", "VGBL"] | None = None
    withholding_tax: Decimal = Field(default=Decimal("0"), ge=0, max_digits=24, decimal_places=2)
    iof: Decimal = Field(default=Decimal("0"), ge=0, max_digits=24, decimal_places=2)

    @field_validator("movement_date")
    @classmethod
    def not_in_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("A data da movimentação não pode estar no futuro.")
        return value

    @model_validator(mode="after")
    def amount_or_quantity(self):
        if self.movement_type == "subscription" and self.redeem_all:
            raise ValueError("Resgate total só vale para resgates.")
        if not self.redeem_all and self.amount is None and self.quantity is None:
            raise ValueError("Informe o valor ou a quantidade de cotas.")
        return self


class CreateFundMovementRequest(FundMovementInput):
    submission_id: UUID


class UpdateFundMovementRequest(FundMovementInput):
    version: int = Field(ge=1)


class FundMovementResponse(MovementResponseBase):
    product: FundProduct
    fund_key: str
    movement_type: Literal["subscription", "redemption"]
    quantity: Decimal
    quota: Decimal
    amount: Decimal
    tax_regime: FundRegime | None = None
    pension_plan: PensionPlan | None = None


class FundComeCotasResponse(BaseModel):
    date: date
    quota: Decimal
    rate: Decimal
    quantity: Decimal
    amount: Decimal


class FundLotResponse(BaseModel):
    """An application (or pension contribution) still held, quotas after come-cotas."""

    movement_id: int
    portfolio_id: int
    investment_account_id: int
    date: date
    quota: Decimal
    amount: Decimal
    applied_quantity: Decimal
    quantity: Decimal
    cost: Decimal
    days: int
    tax_regime: FundRegime
    tax_regime_label: str
    pension_plan: PensionPlan | None = None
    market_value: Decimal | None = None
    gain: Decimal | None = None
    gain_percentage: Decimal | None = None
    rate: Decimal | None = None
    rate_bracket: str | None = None
    tax: Decimal | None = None
    iof: Decimal | None = None
    net_value: Decimal | None = None
    come_cotas_amount: Decimal = Decimal("0")
    come_cotas_quantity: Decimal = Decimal("0")
    come_cotas: list[FundComeCotasResponse] = []


class FundSummaryResponse(BaseModel):
    quantity: Decimal
    cost: Decimal
    quota: Decimal | None = None
    quote_date: date | None = None
    market_value: Decimal | None = None
    unrealized: Decimal | None = None
    realized: Decimal
    result: Decimal | None = None
    # Time-weighted (the Resumo's quota of this investment alone), before and
    # after the tax the redemptions made final.
    result_percentage: Decimal | None = None
    net_result_percentage: Decimal | None = None
    tax: Decimal | None = None
    iof: Decimal | None = None
    net_value: Decimal | None = None
    come_cotas_amount: Decimal = Decimal("0")
    purchases: Decimal
    sales: Decimal


class RedemptionTermsResponse(BaseModel):
    """Both counted from the redemption request: conversion D+30, payment D+32.
    None of them in a closed fund, which takes no request."""

    conversion_days: int | None
    payment_days: int | None
    business_days: bool
    closed: bool = False
    # When a closed fund is expected to end, if known.
    closes_on: date | None = None
    source: Literal["cvm", "user"]
    # The CVM statement the terms came from.
    reported_on: date | None = None


class RedemptionTermsRequest(BaseModel):
    """The days, or ``closed`` (no redemption) with the expected end, if known."""

    conversion_days: int | None = Field(default=None, ge=0, le=3650)
    payment_days: int | None = Field(default=None, ge=0, le=3650)
    business_days: bool = True
    closed: bool = False
    closes_on: date | None = None

    @model_validator(mode="after")
    def days_or_closed(self) -> RedemptionTermsRequest:
        if self.closed:
            if self.conversion_days is not None or self.payment_days is not None:
                raise ValueError("Um fundo fechado não tem prazo de resgate.")
            if self.closes_on is not None and self.closes_on <= date.today():
                raise ValueError("O encerramento tem de ser depois de hoje.")
            return self
        if self.closes_on is not None:
            raise ValueError("Só um fundo fechado tem data de encerramento.")
        if self.conversion_days is None or self.payment_days is None:
            raise ValueError("Informe a cotização e o pagamento, em dias.")
        if self.payment_days < self.conversion_days:
            raise ValueError("A liquidação não pode vir antes da cotização.")
        return self


class FundDetailsResponse(BaseModel):
    instrument_id: int
    key: str
    cnpj: str
    subclass: str | None = None
    name: str
    full_name: str
    fund_name: str | None = None
    product: FundProduct
    classification: str | None = None
    anbima_classification: str | None = None
    status: str | None = None
    fund_type: str | None = None
    come_cotas: bool
    currency: str = "BRL"
    position: PositionResponse | None = None
    movements: list[FundMovementResponse]
    lots: list[FundLotResponse]
    summary: FundSummaryResponse
    # The same shape as an investment's history, for the same charts.
    history: HistoryResponse
    portfolio_id: int | None = None
    investment_account_id: int | None = None
    limitations: list[str] = []
    # The terms in force (the investor's, else CVM's) and CVM's own.
    redemption_terms: RedemptionTermsResponse | None = None
    cvm_redemption_terms: RedemptionTermsResponse | None = None
    # A fund's tax table in force (the investor's, else the registry's) and
    # the registry's own; none for a pension plan (per contribution).
    tax_regime: FundRegime | None = None
    registry_tax_regime: FundRegime | None = None


class FundTaxRegimeRequest(BaseModel):
    tax_regime: Literal["long_term", "short_term", "equity"]
