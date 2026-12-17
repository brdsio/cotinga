import {
  evolutionPath,
  type Period,
  type PortfolioEvolution,
} from "@/lib/reports/portfolio-evolution"
import { cookies } from "next/headers"
import { redirect, unstable_rethrow } from "next/navigation"
import type { Schema } from "@/lib/api-schema"
import {
  groupReturnsPath,
  type GroupReturns,
} from "@/lib/investments/position-summary"

/** What the server answered a fund, bond or title's "available" query with. */
export type BankAvailable = Schema["BankAvailableResponse"]
export type BondAvailable = Schema["BondAvailableResponse"]
export type FundAvailable = Schema["FundAvailableResponse"]
export type CorporateAvailable = Schema["CorporateAvailableResponse"]
export type FundQuote = Schema["FundQuoteResponse"]
export type BondQuote = Schema["BondQuoteResponse"]
export type CorporateQuote = Schema["CorporateQuoteResponse"]
export type InstrumentSession = Schema["InstrumentSessionResponse"]
export type MarketCalendar = Schema["MarketCalendarResponse"]
export type BrokerageImportPreview = Schema["BrokerageImportPreviewResponse"]
export type BrokerageImport = Schema["BrokerageImportResponse"]
/** The `detail` of a sale refused for going below the position. */
export type ShortSaleRefusal = {
  code: string
  message: string
  available?: string | null
}

export type User = Schema["UserResponse"]
export type PortfolioItem = Schema["PortfolioItemResponse"]
export type Institution = Schema["InstitutionResponse"]
export type InvestmentAccount = Schema["InvestmentAccountResponse"]
export type PortfolioOverview = Schema["PortfolioResponse"]
export type InstrumentQuote = Schema["InstrumentQuoteResponse"]
// The vocabularies come from the backend's schemas (Literal fields), so a
// value the server adds reaches the screens through `npm run api:types`.
export type SyncState = Schema["SyncStateResponse"]
export type SyncStatus = SyncState["status"]
/** The step a running sync is on. */
export type SyncStage = NonNullable<SyncState["stage"]>
export type Position = Schema["PositionResponse"]
/** "fund": a fund or pension plan (CVM), with its own detail page;
 * "government_bond": a Tesouro Direto bond; "private_credit": a CDB, RDB
 * ("deposit") or LCI, LCA, LCD, LC ("security") marked to the curve. */
export type AssetClass = Position["asset_class"]
export type ClosedPosition = Schema["ClosedPositionResponse"]
/** `market_check` is null while B3's quotes of the day are fetched; then "ok" or "failed". */
export type Trade = Schema["TradeResponse"]
export type PlannedMovement = Schema["PlannedMovementResponse"]
export type BrokerageNotePreview = Schema["BrokerageNotePreviewResponse"]
export type BrokerageFilePreview = Schema["BrokerageFilePreviewResponse"]
/** A security older notes name only by trading name, still without a ticker. */
export type BrokerageSecurity = Schema["UnresolvedSecurityResponse"]
/** A chosen ticker as B3's quotes know it on the note days. */
export type BrokerageTickerCheck = Schema["TickerCheckResponse"]
export type ListedDetails = Schema["ListedDetailsResponse"]
/** Which class an investment is, and its API segment. */
export type InvestmentClass = Schema["InvestmentClassResponse"]

export type FundMovement = Schema["FundMovementResponse"]
export type FundProduct = FundMovement["product"]
export type PensionPlan = NonNullable<FundMovement["pension_plan"]>
export type FundRegime = NonNullable<FundMovement["tax_regime"]>
/** A quota series of CVM's registry: a class or a subclass. */
export type FundSearchItem = Schema["FundSearchItem"]
/** A Tesouro Direto bond: the Treasury's type and maturity. */
export type BondSearchItem = Schema["BondSearchItem"]
export type BondMovement = Schema["BondMovementResponse"]
/** Where quotas of a fund are held: a redemption comes from one of them. */
export type FundHolding = Schema["FundHolding"]
export type FundComeCotas = Schema["FundComeCotasResponse"]
/** An application (or contribution) still held, quotas after come-cotas. */
export type FundLot = Schema["FundLotResponse"]
export type FundDetails = Schema["FundDetailsResponse"]
/** Both counted from the redemption request: conversion D+30, payment D+32. */
export type RedemptionTerms = Schema["RedemptionTermsResponse"]

const backendUrl = (
  process.env.COTINGA_API_URL ?? "http://127.0.0.1:8000"
).replace(/\/$/, "")

async function authenticatedRequest(
  path: string,
  allowNotFound = false
): Promise<Response> {
  const cookieStore = await cookies()
  const cookie = cookieStore
    .getAll()
    .map(({ name, value }) => `${name}=${value}`)
    .join("; ")
  let response: Response
  try {
    response = await fetch(`${backendUrl}${path}`, {
      cache: "no-store",
      headers: cookie ? { cookie } : undefined,
    })
  } catch (cause) {
    throw new Error(`Não foi possível conectar à API do Cotinga (${path}).`, {
      cause,
    })
  }
  if (response.status === 401) redirect("/login")
  if (allowNotFound && response.status === 404) return response
  if (!response.ok)
    throw new Error(
      `Falha ao carregar dados do Cotinga (${path}): HTTP ${response.status}.`
    )
  return response
}

export async function getCurrentUser(): Promise<User> {
  return (await authenticatedRequest("/api/auth/me")).json()
}
export async function getPortfolio(): Promise<PortfolioOverview> {
  return (await authenticatedRequest("/api/portfolio")).json()
}
export async function getPositions(portfolioId?: number): Promise<Position[]> {
  return (
    await authenticatedRequest(
      `/api/positions${portfolioId ? `?portfolio_id=${portfolioId}` : ""}`
    )
  ).json()
}
/** A strip's percentage; null when it cannot be read (the strip goes without). */
export async function getGroupReturns(
  instrumentIds: number[],
  portfolioId?: number
): Promise<GroupReturns | null> {
  if (!instrumentIds.length) return null
  try {
    return (
      await authenticatedRequest(groupReturnsPath(instrumentIds, portfolioId))
    ).json()
  } catch {
    return null
  }
}
/** What the sync is doing for one instrument the investor holds. */
export type MarketDataStatus = Schema["MarketDataStatusResponse"]
export type RefreshGroup = Schema["RefreshGroupResponse"]
/** The update queue as the investor sees it: what is held goes first
 * ("open"), then what was sold ("closed"); every source goes through it. */
export type MarketDataActivity = Schema["MarketDataActivityResponse"]
/** Null when it cannot be read: the status line waits for the first poll. */
export async function getMarketDataActivity(): Promise<MarketDataActivity | null> {
  try {
    return (await authenticatedRequest("/api/market-data/activity")).json()
  } catch {
    return null
  }
}
export async function getClosedPositions(
  portfolioId?: number
): Promise<ClosedPosition[]> {
  return (
    await authenticatedRequest(
      `/api/positions/closed${portfolioId ? `?portfolio_id=${portfolioId}` : ""}`
    )
  ).json()
}
/** The class of one of the user's investments; null when there is none. */
export async function getInvestmentClass(
  instrumentId: number
): Promise<InvestmentClass | null> {
  const response = await authenticatedRequest(
    `/api/investments/${instrumentId}`,
    true
  )
  return response.status === 404 ? null : response.json()
}

export async function getListedDetails(
  instrumentId: number,
  scope: string
): Promise<ListedDetails | null> {
  const response = await authenticatedRequest(
    `/api/listed/${instrumentId}${scope ? `?${scope}` : ""}`,
    true
  )
  return response.status === 404 ? null : response.json()
}

export async function getFundDetails(
  instrumentId: number,
  scope: string
): Promise<FundDetails | null> {
  const response = await authenticatedRequest(
    `/api/funds/${instrumentId}${scope ? `?${scope}` : ""}`,
    true
  )
  return response.status === 404 ? null : response.json()
}

export type TaxPool = "common" | "day_trade" | "fii"
export type TaxPoolResult = Schema["TaxPoolResponse"]
export type TaxSale = Schema["TaxSaleResponse"]
export type TaxMonth = Schema["TaxMonthResponse"]
export type TaxHolding = Schema["TaxHoldingResponse"]
export type TaxIncome = Schema["TaxIncomeResponse"]
export type TaxNotice = Schema["TaxNoticeItem"]
export type IncomeTax = Schema["IncomeTaxResponse"]
async function exists(path: string): Promise<boolean> {
  const result: { exists?: unknown } = await (
    await authenticatedRequest(path)
  ).json()
  return result.exists === true
}
/** What the menu shows: "Evolução", "Garantias", "Impostos" and "Em carteira/Encerrados". */
export type NavigationFlags = {
  movements: boolean
  trades: boolean
  closed: boolean
  credit: boolean
}
export async function getNavigationFlags(): Promise<NavigationFlags> {
  const [movements, trades, closed, credit] = await Promise.all([
    exists("/api/movements/exists"),
    exists("/api/movements/exists?listed=true"),
    exists("/api/positions/closed/exists"),
    exists("/api/movements/exists?credit=true"),
  ])
  return { movements, trades, closed, credit }
}
/** The running version and, when GitHub has one, the newer release. */
export type AppVersion = Schema["VersionResponse"]
/** With the page, so the menu's notice is there from the start; null when
 *  the API cannot say, since the menu then simply has no notice. */
export async function getAppVersion(): Promise<AppVersion | null> {
  try {
    return (await authenticatedRequest("/api/version")).json()
  } catch (error) {
    unstable_rethrow(error) // The login redirect still goes through.
    return null
  }
}
export async function getPortfolioEvolution(
  portfolioId?: number,
  period: Period = "all"
): Promise<PortfolioEvolution> {
  return (await authenticatedRequest(evolutionPath(portfolioId, period))).json()
}

/** Comparison lines from `start` on, for a chart to open with them drawn;
 *  null when they fail, since the chart then asks for them itself. */
export async function getBenchmarks(
  start: string,
  codes: readonly string[]
): Promise<Schema["BenchmarksResponse"] | null> {
  const query = new URLSearchParams({ start, codes: codes.join(",") })
  try {
    return (await authenticatedRequest(`/api/benchmarks?${query}`)).json()
  } catch (error) {
    unstable_rethrow(error) // The login redirect still goes through.
    return null
  }
}

/** What the FGC and the FGCoop cover in one portfolio's (one CPF's) private fixed income. */
export type Guarantees = Schema["GuaranteesResponse"]
export type GuaranteeGroup = Schema["GuaranteeGroupResponse"]
export async function getGuarantees(portfolioId?: number): Promise<Guarantees> {
  const suffix = portfolioId ? `?portfolio_id=${portfolioId}` : ""
  return (await authenticatedRequest(`/api/guarantees${suffix}`)).json()
}

/** When each investment turns into money, if sold or redeemed today. */
export type Liquidity = Schema["LiquidityResponse"]
export type LiquidityItem = Schema["LiquidityItemResponse"]
export type LiquidityBucket = Schema["LiquidityBucketResponse"]["key"]
export async function getLiquidity(portfolioId?: number): Promise<Liquidity> {
  const suffix = portfolioId ? `?portfolio_id=${portfolioId}` : ""
  return (await authenticatedRequest(`/api/liquidity${suffix}`)).json()
}

/** The portfolio by renda variável, renda fixa and alternativos. */
export type Allocation = Schema["AllocationResponse"]
export type AllocationItem = Schema["AllocationItemResponse"]
export type AllocationGroup = Schema["AllocationGroupResponse"]["key"]
export type AllocationClass = Schema["AllocationClassResponse"]["key"]
export async function getAllocation(portfolioId?: number): Promise<Allocation> {
  const suffix = portfolioId ? `?portfolio_id=${portfolioId}` : ""
  return (await authenticatedRequest(`/api/allocation${suffix}`)).json()
}

export async function getIncomeTax(
  year?: number,
  portfolioId?: number
): Promise<IncomeTax> {
  const query = new URLSearchParams()
  if (year) query.set("year", String(year))
  if (portfolioId) query.set("portfolio_id", String(portfolioId))
  const suffix = query.size ? `?${query}` : ""
  return (await authenticatedRequest(`/api/taxes${suffix}`)).json()
}

/** A payment of the Treasury, or a semiannual custody charge. */
export type BondEvent = Schema["BondEventResponse"]
/** A payment due while bonds were held, with no amount known yet. */
export type BondMissingPayment = Schema["BondMissingPayment"]
/** A purchase still held. */
export type BondLot = Schema["BondLotResponse"]
export type GovernmentBondDetails = Schema["GovernmentBondDetailsResponse"]

export async function getGovernmentBondDetails(
  instrumentId: number,
  scope: string
): Promise<GovernmentBondDetails | null> {
  const response = await authenticatedRequest(
    `/api/government-bonds/${instrumentId}${scope ? `?${scope}` : ""}`,
    true
  )
  return response.status === 404 ? null : response.json()
}

// Bank-issued fixed income (CDB, RDB, LCI, LCA, LCD, LC) --------------------

export type BankTitle = Schema["BankTitleItem"]
/** CDB and RDB are deposits; the letters (LCI, LCA, LCD, LC), securities. */
export type BankKind = BankTitle["kind"]
export type BankProduct = BankTitle["product"]
export type BankIndexer = BankTitle["indexer"]

/** An institution in a quarter of Banco Central's IF.data registry. */
export type BankIssuer = Schema["BankIssuerItem"]

export type BankMovement = Schema["BankMovementResponse"]

export type BankLot = Schema["BankLotResponse"]

export type BankMaturity = Schema["BankMaturityResponse"]

export type BankSecurityDetails = Schema["BankSecurityDetailsResponse"]

export async function getBankSecurityDetails(
  instrumentId: number,
  scope: string
): Promise<BankSecurityDetails | null> {
  const response = await authenticatedRequest(
    `/api/bank-securities/${instrumentId}${scope ? `?${scope}` : ""}`,
    true
  )
  return response.status === 404 ? null : response.json()
}

// Corporate debt: debentures (SND, ANBIMA), CRI and CRA (CVM) ------------------

export type CorporateSearchItem = Schema["CorporateSearchItem"]
/** "debenture", or "securitized" (CRI, CRA). */
export type CorporateKind = CorporateSearchItem["kind"]
export type CorporateProduct = CorporateSearchItem["product"]
export type CorporateIndexer = NonNullable<CorporateSearchItem["indexer"]>
export type CorporateHolding = Schema["CorporateHolding"]

export type CorporateMovement = Schema["CorporateMovementResponse"]

export type CorporatePayment = Schema["CorporatePaymentResponse"]

export type CorporateLot = Schema["CorporateLotResponse"]

export type CorporateDebtDetails = Schema["CorporateDebtDetailsResponse"]

export async function getCorporateDebtDetails(
  instrumentId: number,
  scope: string
): Promise<CorporateDebtDetails | null> {
  const response = await authenticatedRequest(
    `/api/corporate-debt/${instrumentId}${scope ? `?${scope}` : ""}`,
    true
  )
  return response.status === 404 ? null : response.json()
}
