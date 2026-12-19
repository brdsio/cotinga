"""What is computed over the whole portfolio: income tax, the guarantees,
the liquidity, the allocation, the evolution chart, the return of a group of investments and the benchmark
lines."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response

from ..core.errors import ResourceNotFoundError
from ..dependencies import AppRuntime, Authenticated, CsrfProtected, DatabaseSession, TrustedOrigin
from ..investments import evolution
from ..market import benchmarks
from ..reports.allocation import allocation_report, set_allocation_class
from ..reports.guarantees import guarantees_report
from ..reports.income_tax import PortfolioNotFound, income_tax_report
from ..reports.liquidity import liquidity_report
from ..schemas import (
    AllocationResponse,
    BenchmarkPoint,
    BenchmarkSeries,
    BenchmarksResponse,
    GroupReturnsResponse,
    GuaranteesResponse,
    IncomeTaxResponse,
    LiquidityResponse,
)
from ..schemas.reports import AllocationPreferenceRequest

router = APIRouter(tags=["reports"])


@router.get("/api/taxes", response_model=IncomeTaxResponse)
def income_tax(
    db: DatabaseSession,
    auth: Authenticated,
    year: int | None = Query(default=None, ge=1990, le=2100),
    portfolio_id: int | None = None,
):
    """Monthly capital gains (DARF) and the annual return of the year, for one portfolio's CPF.

    Each portfolio is one taxpayer; without ``portfolio_id`` the user's first portfolio."""
    assert auth.user.id is not None
    target = year or date.today().year
    if target > date.today().year:
        raise HTTPException(422, "O ano não pode estar no futuro.")
    try:
        return income_tax_report(db, auth.user.id, target, portfolio_id)
    except PortfolioNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/guarantees", response_model=GuaranteesResponse)
def guarantees(db: DatabaseSession, auth: Authenticated, runtime: AppRuntime, portfolio_id: int | None = None):
    """What the FGC and the FGCoop cover in one portfolio's private fixed
    income, by conglomerate, and what has no guarantee, by issuer.

    Each portfolio is one CPF; without ``portfolio_id`` the user's first."""
    assert auth.user.id is not None
    try:
        return guarantees_report(db, auth.user.id, portfolio_id, runtime.bank_issuers)
    except PortfolioNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/liquidity", response_model=LiquidityResponse)
def liquidity(db: DatabaseSession, auth: Authenticated, portfolio_id: int | None = None):
    """When each investment turns into money, if sold or redeemed today;
    without ``portfolio_id``, every portfolio."""
    assert auth.user.id is not None
    try:
        return liquidity_report(db, auth.user.id, portfolio_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.put("/api/allocation/{instrument_id}", status_code=204)
def change_allocation(
    instrument_id: int, payload: AllocationPreferenceRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin
):
    assert auth.user.id is not None
    try:
        set_allocation_class(
            db, auth.user.id, instrument_id, payload.allocation_class, payload.version, payload.additional_versions
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/api/allocation", response_model=AllocationResponse)
def allocation(db: DatabaseSession, auth: Authenticated, portfolio_id: int | None = None):
    """The portfolio by renda variável, renda fixa and alternativos; without
    ``portfolio_id``, every portfolio."""
    assert auth.user.id is not None
    try:
        return allocation_report(db, auth.user.id, portfolio_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/portfolio/evolution")
def portfolio_evolution(
    db: DatabaseSession,
    auth: Authenticated,
    portfolio_id: int | None = None,
    period: Literal["1m", "6m", "12m", "ytd", "all"] = "all",
) -> Response:
    """Invested capital, market value and quota of one portfolio (or all),
    session by session: the period's points and the one before them
    (``PortfolioEvolutionResponse``). Served from the cache while nothing
    changed, and written out directly: no second validation of thousands
    of points."""
    assert auth.user.id is not None
    try:
        report = evolution.evolution_for(db, auth.user.id, portfolio_id, period)
    except evolution.PortfolioNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(content=report.model_dump_json(), media_type="application/json")


@router.get("/api/portfolio/returns", response_model=GroupReturnsResponse)
def group_returns(
    db: DatabaseSession,
    auth: Authenticated,
    portfolio_id: int | None = None,
    instrument_id: list[int] = Query(default=[], max_length=2000),
):
    """The time-weighted return of these investments together: the
    percentage of a summary strip (Investimentos, Encerrados)."""
    assert auth.user.id is not None
    try:
        gross, net = evolution.group_returns(db, auth.user.id, instrument_id, portfolio_id)
    except evolution.PortfolioNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    return GroupReturnsResponse(result_percentage=gross, net_result_percentage=net)


@router.get("/api/benchmarks", response_model=BenchmarksResponse)
def benchmark_series(
    db: DatabaseSession, auth: Authenticated, start: date, end: date | None = None, codes: str | None = None
):
    """The charts' comparison lines: every benchmark, or the ones in
    ``codes`` (comma separated)."""
    end = end or date.today()
    if start > end:
        raise HTTPException(422, "A data inicial deve ser anterior à final.")
    wanted = tuple(code.strip() for code in codes.split(",") if code.strip()) if codes is not None else None
    if wanted is not None and (unknown := [code for code in wanted if code not in benchmarks.CODES]):
        raise HTTPException(422, f"Índice desconhecido: {', '.join(unknown)}.")
    return BenchmarksResponse(
        start=start,
        end=end,
        series=[
            BenchmarkSeries(
                code=item.code,
                name=item.name,
                source=item.source,
                through=through,
                points=[BenchmarkPoint(day=day, value=value) for day, value in points],
            )
            for item, points, through in benchmarks.series(db, start, end, wanted)
        ],
    )
