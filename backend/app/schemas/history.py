"""The history of one investment, whatever its class: what its chart and timeline draw."""

from __future__ import annotations

import datetime as dt
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    SerializerFunctionWrapHandler,
    model_serializer,
)

from .common import SyncStatus

# As the builders always wrote them: every digit, trailing zeros included.
HistoryDecimal = Annotated[
    Decimal, PlainSerializer(lambda value: format(value, "f"), return_type=str, when_used="json")
]


HistoryEventType = Literal[
    "buy",
    "sell",
    "subscription",
    "contribution",
    "redemption",
    "come_cotas",
    "cash_distribution",
    "dividend",
    "jcp",
    "income",
    "foreign",
    "split",
    "reverse_split",
    "stock_bonus",
    "distribution_gap",
    "coupon",
    "installment",
    "maturity",
]


class HistoryPoint(BaseModel):
    """One day of the chart: the price in today's units and the holding at its end."""

    date: date
    price: HistoryDecimal | None = None
    historical_close: HistoryDecimal | None = None
    source_close: HistoryDecimal | None = None
    source: str | None = None
    source_updated_at: datetime | None = None
    adjustment_basis: str | None = None
    basis_date: date | None = None
    quantity: HistoryDecimal | None = None
    cost: HistoryDecimal | None = None
    market_value: HistoryDecimal | None = None
    unit_factor: HistoryDecimal | None = None
    adjustment_event_ids: list[int] = []
    intraday: bool = False
    # A break the chart shows instead of inventing a price.
    gap: bool = False


class SparseModel(BaseModel):
    """Serialized with the fields its builder set, like the dicts it replaces:
    a trade carries no distribution fields, a bank title's summary only its
    cost. The export script keeps these fields optional in the generated types."""

    model_config = ConfigDict(json_schema_extra={"x-sparse": True})

    @model_serializer(mode="wrap")
    def _only_set(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        fields = type(self).model_fields
        written = {fields[name].alias or name for name in self.model_fields_set} | set(self.model_fields_set)
        return {key: value for key, value in data.items() if key in written}

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema, handler):
        # The serializer only drops unset fields: the fields are still the schema.
        return handler({key: value for key, value in core_schema.items() if key != "serialization"})


class HistoryOriginSource(BaseModel):
    """One document or feed behind an event, for "Consultar origem"."""

    source: str
    label: str
    detail: str
    amount_per_share: HistoryDecimal | None = None
    # Stored copy, served by /api/source-documents/{id}.
    document_id: int | None = None
    url: str | None = None
    reference_date: date | None = None
    retrieved_at: datetime | None = None


class HistoryOrigin(BaseModel):
    sources: list[HistoryOriginSource]
    type_confirmed: bool


class HistoryEvent(SparseModel):
    """Anything the timeline lists: a trade, a fund movement, a distribution,
    a quantity event, a coupon or the maturity. The fields each kind fills
    are its own; the common ones are the id, the type and the date."""

    id: str
    type: HistoryEventType
    date: dt.date | None = None
    # Where the timeline puts it: the payment (or receipt) of a distribution.
    history_date: dt.date | None = None
    observation_date: dt.date | None = None
    source: str | None = None
    portfolio_id: int | None = None
    investment_account_id: int | None = None
    # Trades, fund movements, coupons and maturities.
    trade_id: int | None = None
    quantity: HistoryDecimal | None = None
    unit_price: HistoryDecimal | None = None
    fees: HistoryDecimal | None = None
    amount: HistoryDecimal | None = None
    position_closed: bool | None = None
    day_trade: bool | None = None
    # In today's units, after the quantity events since the record's day.
    unit_factor: HistoryDecimal | None = None
    adjustment_action_ids: list[int] | None = None
    adjusted_quantity: HistoryDecimal | None = None
    adjusted_unit_price: HistoryDecimal | None = None
    # Funds and pension plans.
    withholding: HistoryDecimal | None = None
    iof: HistoryDecimal | None = None
    tax_regime: str | None = None
    pension_plan: str | None = None
    rate: HistoryDecimal | None = None
    # Distributions and quantity events of listed securities.
    action_id: int | None = None
    market_only: bool | None = None
    eligibility_date: dt.date | None = None
    eligibility_basis: Literal["explicit", "before_ex_date", "unknown"] | None = None
    ex_date: dt.date | None = None
    payment_date: dt.date | None = None
    received_date: dt.date | None = None
    eligible_quantity: HistoryDecimal | None = None
    amount_per_share: HistoryDecimal | None = None
    adjusted_amount_per_share: HistoryDecimal | None = None
    yield_: HistoryDecimal | None = Field(default=None, alias="yield")
    gross_amount: HistoryDecimal | None = None
    net_amount: HistoryDecimal | None = None
    status: Literal["received", "receivable", "unconfirmed", "needs_review"] | None = None
    recognition: Literal["automatic", "manual", "pending"] | None = None
    recognition_basis: Literal["manual", "payment_date", "ex_date_convention"] | None = None
    tax_treatment: Literal["estimated", "known", "source_amount_without_tax_estimate"] | None = None
    pending_reason: str | None = None
    manual_override: bool | None = None
    currency: str | None = None
    note: str | None = None
    receipt_account_id: int | None = None
    receipt_version: int | None = None
    calculated_gross_amount: HistoryDecimal | None = None
    actual_gross_amount: HistoryDecimal | None = None
    calculated_withholding: HistoryDecimal | None = None
    superseded: bool | None = None
    origin: HistoryOrigin | None = None
    tax_warning: str | None = None
    ratio_numerator: HistoryDecimal | None = None
    ratio_denominator: HistoryDecimal | None = None
    quantity_before: HistoryDecimal | None = None
    quantity_after: HistoryDecimal | None = None
    # A possible distribution B3's ex codes suggest and no source confirmed.
    marker: str | None = None
    marker_text: str | None = None
    label: str | None = None
    quantity_gap: bool | None = None

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class HistoryCash(BaseModel):
    date: date
    amount: HistoryDecimal
    cumulative_distributions: HistoryDecimal


class HistorySummary(SparseModel):
    """What the ledger adds up to today; the listed securities fill the rest."""

    quantity: HistoryDecimal | None = None
    cost: HistoryDecimal
    average_price: HistoryDecimal | None = None
    market_value: HistoryDecimal | None = None
    unrealized: HistoryDecimal | None = None
    unrealized_percentage: HistoryDecimal | None = None
    realized: HistoryDecimal | None = None
    net_purchases: HistoryDecimal | None = None
    net_sales: HistoryDecimal | None = None
    distributions_received: HistoryDecimal | None = None
    distributions_accounted: HistoryDecimal | None = None
    distributions_unconfirmed: HistoryDecimal | None = None
    distributions_receivable: HistoryDecimal | None = None
    economic_result: HistoryDecimal | None = None
    result_percentage: HistoryDecimal | None = None
    economic_result_partial: bool | None = None
    has_sales: bool | None = None


class HistoryResponse(BaseModel):
    first_purchase_date: date | None = None
    through: date
    points: list[HistoryPoint]
    events: list[HistoryEvent]
    cash_series: list[HistoryCash] = []
    summary: HistorySummary
    limitations: list[str] = []
    updated_at: datetime | None = None
    sync_status: SyncStatus = "pending"
