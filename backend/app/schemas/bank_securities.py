"""Bank-issued fixed income (CDB, RDB, LC, LCI, LCA, LCD) and its issuers."""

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

from .common import BankProduct, Indexer, MovementResponseBase
from .history import HistoryResponse
from .portfolio import PositionResponse


class BankIssuerItem(BaseModel):
    """An institution in a quarter of Banco Central's IF.data registry."""

    cnpj: str  # root, 8 digits
    name: str
    segment: str | None = None
    sr: str | None = None
    status: str | None = None
    status_name: str | None = None
    # The FGC's unit: the financial conglomerate, else the prudential one, else the institution.
    group: str
    group_name: str
    financial_conglomerate: str | None = None
    prudential_conglomerate: str | None = None
    guarantor: Literal["FGC", "FGCoop"]
    period: str


class BankIssuerSearchResponse(BaseModel):
    # False while IF.data's registry has not been downloaded.
    ready: bool
    items: list[BankIssuerItem]


class BankIssuerHistoryResponse(BaseModel):
    issuer: BankIssuerItem | None
    history: list[BankIssuerItem]
    members: list[BankIssuerItem]


class BankTermsInput(BaseModel):
    product: Literal["CDB", "RDB", "LCI", "LCA", "LCD", "LC"]
    issuer_cnpj: str = Field(min_length=8, max_length=18)
    indexer: Literal["prefixado", "cdi", "cdi_spread", "ipca"]
    rate: Decimal = Field(ge=0, le=1000, max_digits=12, decimal_places=4)
    maturity: date
    daily_liquidity: bool = False
    # Bought in the secondary market: each operation a quantity at a unit
    # price (PU), and ``rate`` the purchase's (taxa de compra).
    by_unit: bool = False


class BankHolding(BaseModel):
    portfolio_id: int
    investment_account_id: int


class BankTitleItem(BaseModel):
    instrument_id: int
    code: str
    name: str
    product: BankProduct
    kind: Literal["deposit", "security"]
    issuer_cnpj: str
    issuer_name: str
    indexer: Indexer
    rate: Decimal
    rate_label: str
    maturity: date
    daily_liquidity: bool
    # Operated by quantity and unit price (secondary market).
    by_unit: bool = False
    holdings: list[BankHolding] = []


class BankTitlesResponse(BaseModel):
    items: list[BankTitleItem]


class BankMovementInput(BaseModel):
    portfolio_id: int
    investment_account_id: int
    # An application names the terms (a new title or one already held); a
    # redemption, the title held (``instrument_id``).
    terms: BankTermsInput | None = None
    instrument_id: int | None = None
    movement_type: Literal["application", "redemption", "full_redemption"]
    movement_date: date
    # Application: the amount applied; redemption: the gross amount received.
    amount: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=2)
    # Titles bought in the secondary market: how many, at which unit price
    # (PU de compra, PU de venda). A full redemption stays an amount.
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    unit_price: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    # A purchase by unit price: its rate (taxa de compra), in the title's
    # indexer; a new title's purchase may give it in ``terms.rate`` instead.
    rate: Decimal | None = Field(default=None, ge=0, le=1000, max_digits=12, decimal_places=4)
    withholding_tax: Decimal = Field(default=Decimal("0"), ge=0, max_digits=24, decimal_places=2)
    iof: Decimal = Field(default=Decimal("0"), ge=0, max_digits=24, decimal_places=2)

    @field_validator("movement_date")
    @classmethod
    def not_in_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("A data da operação não pode estar no futuro.")
        return value

    @model_validator(mode="after")
    def title_given(self):
        if self.movement_type == "application" and self.terms is None and self.instrument_id is None:
            raise ValueError("Informe o título da aplicação.")
        if self.movement_type != "application" and self.instrument_id is None:
            raise ValueError("Escolha o título a resgatar.")
        if (self.quantity is None) != (self.unit_price is None):
            raise ValueError("Informe a quantidade e o PU.")
        if self.quantity is not None and self.amount is not None:
            raise ValueError("Informe o valor ou a quantidade e o PU, não os dois.")
        if self.quantity is not None and self.movement_type == "full_redemption":
            raise ValueError("O resgate total é o valor que o banco pagou; para vender por PU, registre uma venda.")
        if self.quantity is None and self.amount is None:
            raise ValueError("Informe o valor da operação.")
        return self


class CreateBankMovementRequest(BankMovementInput):
    submission_id: UUID


class UpdateBankMovementRequest(BankMovementInput):
    version: int = Field(ge=1)


class BankMovementResponse(MovementResponseBase):
    code: str
    kind: Literal["deposit", "security"]
    movement_type: Literal["application", "redemption", "full_redemption"]
    amount: Decimal
    # Titles operated by unit price; a purchase's rate.
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    rate: Decimal | None = None


class BankAvailableResponse(BaseModel):
    """A title's value on the curve in a portfolio and platform on a day,
    and what a redemption would withhold."""

    value: Decimal
    cost: Decimal
    # Titles operated by unit price: units held and the average unit on the curve.
    quantity: Decimal | None = None
    unit_value: Decimal | None = None
    tax: Decimal | None = None
    iof: Decimal | None = None
    matured_on: date | None = None


class BankLotResponse(BaseModel):
    movement_id: int
    portfolio_id: int
    investment_account_id: int
    date: date
    amount: Decimal
    cost: Decimal
    days: int
    value: Decimal
    # Titles operated by unit price: units left, the PU paid and the purchase's rate.
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    purchase_rate: Decimal | None = None
    purchase_rate_label: str | None = None
    gain: Decimal
    gain_percentage: Decimal | None = None
    rate: Decimal
    rate_bracket: str
    tax: Decimal
    iof: Decimal
    net_value: Decimal


class BankMaturityResponse(BaseModel):
    date: date
    portfolio_id: int
    investment_account_id: int
    gross: Decimal
    cost: Decimal
    tax: Decimal
    iof: Decimal
    net: Decimal


class BankSummaryResponse(BaseModel):
    cost: Decimal
    value: Decimal
    value_date: date
    unrealized: Decimal
    realized: Decimal
    # Realized plus unrealized; the percentages are time-weighted (chained
    # between flows), before and after the IR and IOF the redemptions withheld.
    result: Decimal
    result_percentage: Decimal | None = None
    net_result_percentage: Decimal | None = None
    # Estimates of redeeming everything today.
    tax: Decimal
    iof: Decimal
    net_value: Decimal
    purchases: Decimal
    proceeds: Decimal
    taxes_paid: Decimal
    # What the maturity would pay, gross, at the curve with today's CDI and IPCA repeated.
    projected_maturity_value: Decimal | None = None


class BankSecurityDetailsResponse(BaseModel):
    instrument_id: int
    code: str
    name: str
    product: BankProduct
    product_name: str
    kind: Literal["deposit", "security"]
    indexer: Indexer
    rate: Decimal
    rate_label: str
    maturity: date
    daily_liquidity: bool
    by_unit: bool = False
    # Titles operated by unit price: the average unit on the curve at ``summary.value_date``.
    unit_value: Decimal | None = None
    exempt: bool
    issuer: BankIssuerItem
    # The issuer as the registry described it on the first application, when it differs.
    issuer_then: BankIssuerItem | None = None
    currency: str = "BRL"
    position: PositionResponse | None = None
    movements: list[BankMovementResponse]
    maturities: list[BankMaturityResponse]
    lots: list[BankLotResponse]
    summary: BankSummaryResponse
    matured_on: date | None = None
    # The issuer's liquidation (decree): from then on the title is worth what the FGC paid.
    liquidated_on: date | None = None
    history: HistoryResponse
    portfolio_id: int | None = None
    investment_account_id: int | None = None
    limitations: list[str] = []
