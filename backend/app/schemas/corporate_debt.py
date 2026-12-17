"""Corporate debt: debentures (SND, ANBIMA), CRI and CRA (CVM)."""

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

from .common import CorporateProduct, Indexer, MovementResponseBase
from .history import HistoryResponse
from .portfolio import PositionResponse


class CorporateHolding(BaseModel):
    portfolio_id: int
    investment_account_id: int


class CorporateSearchItem(BaseModel):
    kind: Literal["debenture", "securitized"]
    product: CorporateProduct
    code: str
    name: str
    issuer: str
    isin: str | None = None
    maturity: date | None = None
    rate_label: str | None = None
    situation: str | None = None
    exempt: bool = False
    # CRI and CRA: the rate as the CVM report has it, and how it was read.
    indexer: Indexer | None = None
    rate: Decimal | None = None
    instrument_id: int | None = None
    holdings: list[CorporateHolding] = []


class CorporateSearchResponse(BaseModel):
    ready: bool
    items: list[CorporateSearchItem]


class CorporateQuoteResponse(BaseModel):
    code: str
    quote_date: date
    price: Decimal
    # anbima (indicative), curve (SND's PU par), cvm (the series' value over its certificates).
    source: Literal["anbima", "curve", "cvm"]
    suggested_price: str


class CorporateAvailableResponse(BaseModel):
    quantity: Decimal
    price: Decimal | None = None
    value: Decimal | None = None
    tax: Decimal | None = None
    iof: Decimal | None = None
    closed_on: date | None = None


class CorporateMovementInput(BaseModel):
    portfolio_id: int
    investment_account_id: int
    kind: Literal["debenture", "securitized"]
    code: str = Field(min_length=4, max_length=24)
    # CRI and CRA whose rate the CVM report does not tell: the investor's.
    indexer: Literal["prefixado", "cdi", "cdi_spread", "ipca"] | None = None
    rate: Decimal | None = Field(default=None, ge=0, le=1000, max_digits=12, decimal_places=4)
    # purchase, sale; interest and amortization of a CRI or CRA typed from the statement.
    movement_type: Literal["purchase", "sale", "interest", "amortization"]
    movement_date: date
    unit_price: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    sell_all: bool = False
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
    def quantity_given(self):
        if self.movement_type != "sale" and self.sell_all:
            raise ValueError("Vender tudo só vale para vendas.")
        if not self.sell_all and self.quantity is None:
            raise ValueError("Informe a quantidade.")
        if self.movement_type in ("interest", "amortization") and self.kind != "securitized":
            raise ValueError("Os pagamentos das debêntures vêm do SND.")
        return self


class CreateCorporateMovementRequest(CorporateMovementInput):
    submission_id: UUID


class UpdateCorporateMovementRequest(CorporateMovementInput):
    version: int = Field(ge=1)


class CorporateMovementResponse(MovementResponseBase):
    code: str
    kind: Literal["debenture", "securitized"]
    movement_type: Literal["purchase", "sale", "interest", "amortization"]
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    fees: Decimal = Decimal("0")


class CorporatePaymentResponse(BaseModel):
    kind: str  # interest, amortization, premium, maturity, redemption, other
    label: str
    date: date
    portfolio_id: int
    investment_account_id: int
    quantity: Decimal
    unit_value: Decimal
    gross: Decimal
    cost: Decimal
    tax: Decimal
    net: Decimal
    source: str  # snd, cvm, user, estimated
    movement_id: int | None = None


class CorporateUnpaidResponse(BaseModel):
    label: str
    date: date
    portfolio_id: int
    investment_account_id: int
    quantity: Decimal
    unit_value: Decimal


class CorporateLotResponse(BaseModel):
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
    market_value: Decimal
    gain: Decimal
    gain_percentage: Decimal | None = None
    rate: Decimal
    rate_bracket: str
    tax: Decimal
    iof: Decimal
    net_value: Decimal


class CorporateSummaryResponse(BaseModel):
    quantity: Decimal
    cost: Decimal
    price: Decimal | None = None
    price_date: date | None = None
    # curve (debentures: the curve of the purchase), cvm (CRI, CRA), purchase.
    price_source: str | None = None
    market_value: Decimal
    # Debentures: the position on the issue's curve (the PU on the curve,
    # nominal value plus interest at the issue's rate). It differs from
    # ``market_value`` when bought above or below it.
    issue_value: Decimal | None = None
    unrealized: Decimal
    realized: Decimal
    result: Decimal
    # Time-weighted (the Resumo's quota of this investment alone), before and
    # after the tax the redemptions made final.
    result_percentage: Decimal | None = None
    net_result_percentage: Decimal | None = None
    tax: Decimal
    iof: Decimal
    net_value: Decimal
    income: Decimal
    purchases: Decimal
    proceeds: Decimal
    taxes_paid: Decimal


class CorporateValueJump(BaseModel):
    """A month whose value per certificate jumped in CVM's report: shown,
    and flagged, with the series' quantity before and after."""

    month: date
    before: Decimal
    after: Decimal
    quantity_before: Decimal | None = None
    quantity_after: Decimal | None = None


class CorporateDebtDetailsResponse(BaseModel):
    instrument_id: int
    kind: Literal["debenture", "securitized"]
    product: CorporateProduct
    code: str
    name: str
    issuer: str
    issuer_cnpj: str | None = None
    isin: str | None = None
    maturity: date | None = None
    rate_label: str | None = None
    rate_text: str | None = None
    indexer: Indexer | None = None
    rate: Decimal | None = None
    exempt: bool
    situation: str | None = None
    currency: str = "BRL"
    position: PositionResponse | None = None
    movements: list[CorporateMovementResponse]
    payments: list[CorporatePaymentResponse]
    unpaid: list[CorporateUnpaidResponse] = []
    # CRI and CRA: months whose value per certificate dropped with no payment reported.
    possible_payments: list[date] = []
    value_jumps: list[CorporateValueJump] = []
    upcoming: list[CorporatePaymentResponse] = []
    lots: list[CorporateLotResponse]
    summary: CorporateSummaryResponse
    closed_on: date | None = None
    history: HistoryResponse
    portfolio_id: int | None = None
    investment_account_id: int | None = None
    limitations: list[str] = []
