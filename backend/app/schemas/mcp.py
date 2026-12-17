"""What the MCP server answers when its tool is not a screen's response:
the portfolios without the institution catalog, the evolution and the
benchmarks condensed to what fits in a conversation, and the changes
prepared and confirmed."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from .common import PlainDecimal


class McpPortfolio(BaseModel):
    id: int
    name: str


class McpAccount(BaseModel):
    id: int
    # The institution's name; None for an account without one.
    institution: str | None
    nickname: str | None
    currency: str


class McpPortfoliosResponse(BaseModel):
    investor: str
    portfolios: list[McpPortfolio]
    accounts: list[McpAccount]


class McpEvolutionPoint(BaseModel):
    day: date
    applied: PlainDecimal
    market_value: PlainDecimal
    result: PlainDecimal
    # Starts at 1 on the first trade; moves only with the market.
    quota: PlainDecimal


class McpEvolutionResponse(BaseModel):
    portfolio_id: int | None
    through: date
    since: date | None
    # The quota's change over the period, in percent; None without points.
    return_percentage: PlainDecimal | None
    # The period's base, the last session of each month and the last one.
    points: list[McpEvolutionPoint]
    limitations: list[str]


class McpBenchmarkChange(BaseModel):
    code: str
    name: str
    source: str
    first_day: date | None
    last_day: date | None
    # The change from the first to the last value of the range, in percent;
    # None when the range has fewer than two values.
    change_percentage: PlainDecimal | None


class McpBenchmarksResponse(BaseModel):
    start: date
    end: date
    benchmarks: list[McpBenchmarkChange]


class McpReferencePrice(BaseModel):
    key: str
    day: date
    price: PlainDecimal


class McpChange(BaseModel):
    """A change prepared, not saved: what it would do, to show the person."""

    # What ``confirm_changes`` takes.
    change_id: str
    summary: str
    saved: Literal[False] = False
    # The record now; None for a new one.
    before: dict[str, Any] | None
    # The record as it would be saved; None for a deletion.
    after: dict[str, Any] | None
    # The investment's position with the change; None when closed.
    position_after: dict[str, Any] | None
    warnings: list[str]


class McpConfirmation(BaseModel):
    change_id: str
    status: Literal["saved", "failed", "not_attempted"]
    message: str
    # The record saved, with its id and version; None for a deletion.
    record: dict[str, Any] | None = None
