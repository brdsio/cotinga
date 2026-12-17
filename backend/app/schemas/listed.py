"""Listed securities (B3): trades, quotes, the investment's page and the distributions."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    Field,
    field_validator,
    model_validator,
)

from .history import HistoryResponse
from .portfolio import PositionResponse


class TickerRequest(BaseModel):
    ticker: str = Field(min_length=4, max_length=12, pattern=r"^[A-Za-z0-9]+$")
    # A code no longer traded is known only from the official quotes of its years.
    trade_date: date | None = None


class TradeInput(BaseModel):
    portfolio_id: int
    investment_account_id: int
    ticker: str = Field(min_length=4, max_length=12, pattern=r"^[A-Za-z0-9]+$")
    trade_date: date
    quantity: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    # Ten places, as the note import stores the average price of its lines.
    unit_price: Decimal = Field(gt=0, max_digits=24, decimal_places=10)
    fees: Decimal = Field(default=Decimal("0"), ge=0, max_digits=24, decimal_places=8)
    operation_type: Literal["buy", "sell"] = "buy"
    instrument_type: Literal["STOCK", "FII", "FIAGRO", "FI_INFRA", "FIP_IE", "ETF", "BDR", "BDR_ETF"] | None = None
    # Confirms a sale that goes below the holding (venda a descoberto).
    short_sale: bool = False

    @field_validator("trade_date")
    @classmethod
    def not_in_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("A data da operação não pode estar no futuro.")
        return value

    @field_validator("ticker")
    @classmethod
    def normalize_ticker(cls, value: str) -> str:
        return value.strip().upper()


class CreateTradeRequest(TradeInput):
    submission_id: UUID


class UpdateTradeRequest(TradeInput):
    version: int = Field(ge=1)


class DeleteTradeRequest(BaseModel):
    version: int = Field(ge=1)


class TradeResponse(BaseModel):
    id: int
    instrument_id: int
    portfolio_id: int
    investment_account_id: int
    ticker: str
    market: str
    trade_date: date
    quantity: Decimal
    unit_price: Decimal
    fees: Decimal
    gross_value: Decimal
    total_disbursement: Decimal
    created_at: datetime
    version: int = 1
    operation_type: Literal["buy", "sell"] = "buy"
    short_sale: bool = False
    # None while B3's quotes of the day are being fetched; "ok" or "failed".
    market_check: Literal["ok", "failed"] | None = None
    market_check_note: str | None = None


class InstrumentQuoteResponse(BaseModel):
    instrument_id: int
    ticker: str
    market: str
    currency: str
    current_price: Decimal | None
    current_price_time: datetime | None
    last_close: Decimal | None
    last_trading_date: date | None
    suggested_unit_price: str | None


class InstrumentSessionResponse(BaseModel):
    """One B3 session of a code, prices as traded that day (official history)."""

    ticker: str
    traded_ticker: str
    trading_date: date
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    close: Decimal
    suggested_unit_price: str
    # "b3": the official session; "yahoo": its close while B3's year is fetched.
    source: str = "b3"


class PositionComponentResponse(BaseModel):
    portfolio_id: int
    investment_account_id: int
    quantity: Decimal
    acquisition_cost: Decimal


class ListedDetailsResponse(BaseModel):
    instrument_id: int
    ticker: str
    market: str
    currency: str
    instrument_type: str | None = None
    classification_source: str | None = None
    position: PositionResponse | None
    trades: list[TradeResponse]
    components: list[PositionComponentResponse]
    deleted_count: int
    portfolio_id: int | None
    investment_account_id: int | None
    history: HistoryResponse


class ConfirmDistributionRequest(BaseModel):
    portfolio_id: int
    investment_account_id: int
    credited_date: date | None = None
    gross_amount: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    withholding: Decimal | None = Field(default=None, ge=0, max_digits=24, decimal_places=8)
    net_amount: Decimal | None = Field(default=None, ge=0, max_digits=24, decimal_places=8)
    note: str | None = Field(default=None, max_length=1000)
    receipt_account_id: int | None = Field(default=None, gt=0)
    version: int = Field(default=0, ge=0)
    restore_automatic: bool = False

    @model_validator(mode="after")
    def validate_receipt(self):
        if self.credited_date is not None and self.credited_date > date.today():
            raise ValueError("O recebimento não pode estar no futuro.")
        if self.restore_automatic:
            return self
        if self.net_amount is None and (self.gross_amount is None or self.withholding is None):
            raise ValueError("Informe o valor recebido.")
        if self.withholding is not None and self.gross_amount is None:
            raise ValueError("Informe o bruto para registrar a retenção.")
        if self.withholding is not None and self.withholding > self.gross_amount:
            raise ValueError("A retenção não pode exceder o valor bruto.")
        # Actual credited cash can include other adjustments. Never infer tax
        # from its difference to the gross entitlement.
        return self
