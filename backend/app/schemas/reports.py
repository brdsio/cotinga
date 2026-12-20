"""What is computed over the whole portfolio: income tax, the evolution and the benchmarks."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
)

from .common import AssetClass, PlainDecimal, Product

# Imposto de renda (renda variável, um CPF). Pools: "common" (ações, ETF e BDR,
# 15%), "day_trade" (os mesmos ativos no mesmo dia e plataforma, 20%) and
# "fii" (FII e Fiagro, 20%): a loss only offsets gains of its own pool.
TaxPool = Literal["common", "day_trade", "fii"]


class TaxPoolResponse(BaseModel):
    pool: TaxPool
    rate: Decimal
    # Taxable result of the month (exempt stock gains left out).
    result: Decimal
    # Loss carried in from earlier months (and years), before this month.
    loss_before: Decimal = Decimal("0")
    loss_used: Decimal
    taxable: Decimal
    tax: Decimal
    loss_after: Decimal
    # IRRF of the month's notes on this pool's sales (each return form asks
    # for it in its own sheet: operações comuns, day trade, FII).
    withholding: Decimal = Decimal("0")


class TaxSaleResponse(BaseModel):
    """What one sale (or the cover of a short) realized, at the CPF's average cost."""

    trade_date: date
    instrument_id: int
    ticker: str
    category: str
    day_trade: bool
    quantity: Decimal
    sale_value: Decimal
    cost: Decimal
    result: Decimal


class TaxMonthResponse(BaseModel):
    month: date
    # Ações sold outside day trade: up to R$ 20 mil their gains are exempt.
    stock_sales: Decimal
    exempt: bool
    exempt_gain: Decimal
    result: Decimal
    loss_after: Decimal
    tax: Decimal
    # IRRF of the month's operations, and what of it (and earlier months') offset the tax.
    withholding_month: Decimal
    withholding_used: Decimal
    # A DARF under R$ 10 waits for the next month.
    previous_darf: Decimal
    darf: Decimal
    carried: Decimal
    due_date: date | None
    pools: list[TaxPoolResponse]
    sales: list[TaxSaleResponse]


class TaxHoldingResponse(BaseModel):
    instrument_id: int
    # As the investments list names it: the ticker, or the fund's, bond's
    # or title's name.
    ticker: str
    name: str | None
    # A listed asset's tax category; else fund, pension, government_bond,
    # bank or corporate.
    category: str
    # Group and code of the return's Bens e Direitos ("07.03") and their
    # short name ("FII"): ``reports/tax_assets.py``.
    code: str
    code_name: str
    # For the link to the investment's page.
    asset_class: AssetClass
    product: str | None = None
    # Units held on each 31 December; None where there are none (bank titles).
    previous_quantity: Decimal | None
    previous_cost: Decimal
    quantity: Decimal | None
    cost: Decimal


class TaxIncomeResponse(BaseModel):
    instrument_id: int
    ticker: str
    category: str
    # dividend, income and exempt_fixed_income (LCI, LCA, CRI, CRA,
    # incentivized debentures: code 12): isentos; jcp (code 10) and
    # fixed_income (applications, funds and fixed income ETFs: code 06):
    # tributação exclusiva; foreign: BDR (carnê-leão). Pension redemptions:
    # pension_exclusive (regressive table, tributação exclusiva, code 12
    # "Outros") and pension_taxable (progressive table, a taxable income
    # from a company, its 15% withheld offset in the return).
    kind: Literal[
        "dividend",
        "income",
        "jcp",
        "foreign",
        "fixed_income",
        "exempt_fixed_income",
        "pension_exclusive",
        "pension_taxable",
    ]
    gross: Decimal
    withholding: Decimal | None
    net: Decimal


class TaxContributionResponse(BaseModel):
    """PGBL contributions of the year: Pagamentos Efetuados, code 36."""

    instrument_id: int
    ticker: str
    amount: Decimal


class TaxNoticeItem(BaseModel):
    instrument_id: int
    ticker: str
    count: int = 1
    day: date | None = None


class IncomeTaxResponse(BaseModel):
    year: int
    years: list[int]
    # The taxpayer: each portfolio is one person (one CPF).
    portfolio_id: int
    months: list[TaxMonthResponse]
    holdings: list[TaxHoldingResponse]
    incomes: list[TaxIncomeResponse]
    exempt_stock_gains: Decimal
    exempt_fund_gains: Decimal
    losses: list[TaxPoolResponse]
    withholding_left: Decimal
    # Instruments without a type (no rate), trades B3 contradicts, and bonus
    # shares that entered at zero cost.
    unclassified: list[TaxNoticeItem]
    unverified: list[TaxNoticeItem]
    bonuses: list[TaxNoticeItem]
    # Whether the portfolio has a B3 trade: the DARF only exists with one.
    listed: bool = False
    # PGBL plans held (not a bem: their contributions go to Pagamentos
    # Efetuados) and multimarket funds (07.13 or 07.01, by the statement).
    pgbl_plans: list[str] = []
    pension_contributions: list[TaxContributionResponse] = []
    multimarket_funds: list[str] = []


class PortfolioEvolutionPoint(BaseModel):
    day: date
    # Cost of the units held (steps with purchases and sales).
    invested: PlainDecimal
    # Money put in and not taken out: purchases minus sales, distributions
    # and come-cotas since the first trade. ``market_value − applied`` is the
    # result.
    applied: PlainDecimal
    # Units of the day times the day's close (mark to market).
    market_value: PlainDecimal
    # Cash in and out of the portfolio that day.
    purchases: PlainDecimal
    sales: PlainDecimal
    distributions: PlainDecimal
    # Income tax funds withheld in quotas that day (come-cotas): out of the
    # portfolio like a sale, so the quota follows the funds' own quotas.
    taxes: PlainDecimal = Decimal("0")
    # Tax a fund redemption made final that day: IR and IOF withheld, and the
    # come-cotas of the quotas redeemed. A loss of the result (as Encerrados
    # shows it), not of the quota.
    redemption_taxes: PlainDecimal = Decimal("0")
    # Market result since the first purchase: value changes minus money put
    # in, plus money taken out and distributions, less ``redemption_taxes``.
    result: PlainDecimal
    # Starts at 1; moves only with the market.
    quota: PlainDecimal


class GroupReturnsResponse(BaseModel):
    """Time-weighted return of the investments a summary strip adds up,
    before and after the tax their redemptions made final."""

    result_percentage: Decimal | None = None
    net_result_percentage: Decimal | None = None


class PortfolioEvolutionResponse(BaseModel):
    # None: every portfolio of the user, with their flows summed.
    portfolio_id: int | None
    through: date
    # The day the period starts; None when the points go back to the first
    # trade. The first point is the one before it, the base of the period.
    since: date | None = None
    points: list[PortfolioEvolutionPoint]
    limitations: list[str]


class BenchmarkPoint(BaseModel):
    day: date
    # CDI and IPCA: accumulated factor, 1 on the first day of the range.
    # S&P 500 in reais: the index times the PTAX dollar. Others as published
    # (points; the dollar in reais).
    value: Decimal


class BenchmarkSeries(BaseModel):
    code: Literal["cdi", "ipca", "ibov", "smll", "ifix", "imab", "imab5", "imab5p", "irfm", "spx", "spx_brl", "usd"]
    name: str
    source: str
    # Last day with a value, inside the range or not (IPCA: the end of the last
    # month published); None before the first download.
    through: date | None
    points: list[BenchmarkPoint]


class BenchmarksResponse(BaseModel):
    start: date
    end: date
    series: list[BenchmarkSeries]


# Garantias: what the FGC and the FGCoop cover in one CPF's private fixed income.


class GuaranteeTitleResponse(BaseModel):
    instrument_id: int
    name: str
    asset_class: AssetClass
    product: Product | None = None
    value: Decimal


class GuaranteeGroupResponse(BaseModel):
    """A conglomerate (FGC), a cooperative (FGCoop) or, without guarantee, an issuer."""

    # The conglomerate's code (C0080099) or the institution's CNPJ root.
    key: str
    name: str
    guarantor: Literal["FGC", "FGCoop"] | None
    # The issuer's liquidation, when recorded on its titles: the guarantee is being paid.
    liquidated_on: date | None = None
    value: Decimal = Decimal("0")
    covered: Decimal = Decimal("0")
    above: Decimal = Decimal("0")
    titles: list[GuaranteeTitleResponse] = []


class GuaranteesResponse(BaseModel):
    portfolio_id: int
    as_of: date
    # R$ 250 mil per CPF and conglomerate (or cooperative).
    limit: Decimal
    # R$ 1 milhão per CPF every four years, the FGC's only.
    ceiling: Decimal
    covered: Decimal
    above: Decimal
    unsecured: Decimal
    # The part of ``covered`` that counts against ``ceiling``.
    fgc_covered: Decimal
    insured: list[GuaranteeGroupResponse]
    unsecured_groups: list[GuaranteeGroupResponse]


# Liquidez: when each investment turns into money, if sold or redeemed today.
# "settlement": D+N after the request; "daily": the same day (bank titles with
# daily liquidity); "maturity": only at maturity; "lockup": Educa+ and Renda+
# bought less than 60 days ago; "missing_terms": a fund without redemption
# terms, CVM's or the investor's; "closed": a fund without redemption, paid when
# it ends; "unknown": no maturity known.
LiquidityRule = Literal["settlement", "daily", "maturity", "lockup", "closed", "missing_terms", "unknown"]
# Up to D+1 and D+5 (business days), then up to 30, 90 and 180 days, 1 and 5
# years, and beyond. "closed": a closed fund without a known end.
LiquidityBucket = Literal["d1", "d5", "m1", "m3", "m6", "y1", "y5", "later", "closed", "unknown"]


class LiquidityItemResponse(BaseModel):
    instrument_id: int
    name: str
    asset_class: AssetClass
    product: Product | None = None
    value: Decimal
    rule: LiquidityRule
    # The N of D+N (settlement, daily), and whether it counts business days.
    days: int | None = None
    business_days: bool = True
    # A fund's quota day, also from the request: shown, it does not change the date.
    conversion_days: int | None = None
    # The funds' terms: the investor's or CVM's.
    terms_source: Literal["cvm", "user"] | None = None
    # When a closed fund is expected to end, as typed.
    closes_on: date | None = None
    # The end of the Educa+ and Renda+ lockup.
    unlocks_on: date | None = None
    available_on: date | None = None
    bucket: LiquidityBucket


class LiquidityBucketResponse(BaseModel):
    key: LiquidityBucket
    value: Decimal


class LiquidityResponse(BaseModel):
    # None: every portfolio.
    portfolio_id: int | None
    as_of: date
    total: Decimal
    buckets: list[LiquidityBucketResponse]
    items: list[LiquidityItemResponse]


# Alocação: the portfolio by what each investment is for the investor.
# "equity" (renda variável), "fixed_income" (renda fixa) and "alternative"
# (alternativos).
AllocationGroup = Literal["equity", "fixed_income", "alternative"]
# Inside renda variável, the kind of asset; inside renda fixa, the indexer
# ("post": Selic and CDI, "pre": prefixado, "inflation": IPCA and IGP-M);
# inside alternativos, the fund's strategy.
AllocationClass = Literal[
    "stocks",
    "fii",
    "etf",
    "bdr",
    "equity_funds",
    "other_listed",
    "post",
    "pre",
    "inflation",
    "multimarket",
    "currency",
]


class AllocationPreferenceRequest(BaseModel):
    additional_versions: dict[int, int] | None = None
    allocation_class: AllocationClass | None
    version: int


class AllocationItemResponse(BaseModel):
    additional_versions: dict[int, int] | None = None
    multiple_maturities: bool = False
    mixed_automatic_classes: bool = False
    automatic_class: AllocationClass
    manual: bool
    version: int
    instrument_id: int
    name: str
    asset_class: AssetClass
    product: Product | None = None
    group: AllocationGroup
    allocation_class: AllocationClass
    # What the investment is, in the registry's words: "Tesouro IPCA+", "CDB",
    # "Debênture", "Fundo · Renda Fixa Indexados", "Fiagro".
    detail: str
    # True when the class is a guess: a fixed income fund or title whose
    # indexer is not known is counted as post-fixed.
    presumed: bool = False
    value: Decimal


class AllocationClassResponse(BaseModel):
    key: AllocationClass
    value: Decimal


class AllocationGroupResponse(BaseModel):
    key: AllocationGroup
    value: Decimal
    classes: list[AllocationClassResponse]


class AllocationResponse(BaseModel):
    # None: every portfolio.
    portfolio_id: int | None
    as_of: date
    total: Decimal
    groups: list[AllocationGroupResponse]
    items: list[AllocationItemResponse]
