import type {
  BankProduct,
  CorporateKind,
  FundProduct,
  FundRegime,
  InvestmentAccount,
  PortfolioItem,
} from "@/lib/api"
import type { ApiSegment } from "@/lib/asset-routes"
import { accountLabel } from "@/lib/investments/movement-place"

/**
 * An address that opens a movement form already filled, for whoever drives
 * the screens (a person with a bookmark, or an agent in the browser):
 * `/investments?register=listed&operation=buy&asset=PETR4&date=2026-12-03`.
 * Opening it never saves anything: the form still waits for its button.
 */

type Query = Record<string, string | string[] | undefined>

export type Operation = "buy" | "sell" | "payment"

export type RegisterLink = {
  segment: ApiSegment
  /** Funds: a fund or a pension plan. */
  product: FundProduct
  /** Corporate debt: a debenture, or a CRI or CRA. */
  kind: CorporateKind
  /** Buy (application, subscription, purchase), sell (redemption, sale)
   * or, for a CRI or CRA, a payment typed from the statement. */
  operation: Operation
  /** What is bought or sold: a ticker, a fund's CNPJ or name, a bond's
   * name or code, a debenture's or certificate's code, a bank's CNPJ or
   * name (a new bank title) or the title's name (a redemption). */
  asset?: string
  date?: string
  quantity?: string
  price?: string
  fees?: string
  amount?: string
  /** Pension: PGBL or VGBL, and the tax table. */
  plan?: "PGBL" | "VGBL"
  regime?: FundRegime
  /** A new bank title's terms. */
  bankProduct?: BankProduct
  indexer?: "prefixado" | "cdi" | "cdi_spread" | "ipca"
  rate?: string
  maturity?: string
  daily?: boolean
  /** A CRI or CRA payment: interest or amortization. */
  payment?: "interest" | "amortization"
  /** An id or a name. */
  portfolio?: string
  account?: string
}

const SEGMENTS: Record<string, ApiSegment> = {
  listed: "listed",
  funds: "funds",
  pension: "funds",
  "government-bonds": "government-bonds",
  "bank-securities": "bank-securities",
  "corporate-debt": "corporate-debt",
  debentures: "corporate-debt",
  securitized: "corporate-debt",
}

/** Each class's own word for a purchase or a sale, besides buy and sell. */
const OPERATIONS: Record<string, Operation> = {
  buy: "buy",
  purchase: "buy",
  subscription: "buy",
  application: "buy",
  sell: "sell",
  sale: "sell",
  redemption: "sell",
  payment: "payment",
}

const BANK_PRODUCTS = ["CDB", "RDB", "LCI", "LCA", "LCD", "LC"] as const
const INDEXERS = ["prefixado", "cdi", "cdi_spread", "ipca"] as const
const REGIMES = [
  "long_term",
  "short_term",
  "equity",
  "regressive",
  "progressive",
] as const

function text(query: Query, name: string): string | undefined {
  const value = query[name]
  const first = Array.isArray(value) ? value[0] : value
  const trimmed = first?.trim()
  return trimmed ? trimmed : undefined
}

function oneOf<T extends string>(
  value: string | undefined,
  options: readonly T[]
): T | undefined {
  return options.find((item) => item.toLowerCase() === value?.toLowerCase())
}

/** "2026-12-03" or "03/12/2026" as an ISO date; anything else is dropped. */
export function linkDate(value: string | undefined): string | undefined {
  if (!value) return undefined
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  const brazilian = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(value)
  const parts = iso
    ? [iso[1], iso[2], iso[3]]
    : brazilian
      ? [brazilian[3], brazilian[2], brazilian[1]]
      : null
  if (!parts) return undefined
  const [year, month, day] = parts
  const date = new Date(Date.UTC(+year, +month - 1, +day))
  return date.getUTCMonth() === +month - 1 && date.getUTCDate() === +day
    ? `${year}-${month}-${day}`
    : undefined
}

/** A number as the fields take it: "1.234,56", "1234,56" and "1234.56"
 * are all 1234.56. Anything else is dropped. */
export function linkNumber(value: string | undefined): string | undefined {
  if (!value) return undefined
  const plain = value.replace(/\s|R\$|%/g, "")
  const normalized = plain.includes(",")
    ? plain.replace(/\./g, "").replace(",", ".")
    : plain
  return /^\d+(\.\d+)?$/.test(normalized) ? normalized : undefined
}

/** The form the address asks for, or null when it asks for none. */
export function parseRegisterLink(query: Query): RegisterLink | null {
  const register = text(query, "register")?.toLowerCase()
  const segment = register ? SEGMENTS[register] : undefined
  if (!segment) return null
  const operation =
    OPERATIONS[text(query, "operation")?.toLowerCase() ?? ""] ?? "buy"
  const kind: CorporateKind =
    register === "securitized" ||
    text(query, "kind")?.toLowerCase() === "securitized"
      ? "securitized"
      : "debenture"
  const daily = text(query, "daily")?.toLowerCase()
  const link: RegisterLink = {
    segment,
    product:
      register === "pension" ||
      text(query, "product")?.toLowerCase() === "pension"
        ? "pension"
        : "fund",
    kind,
    // Only a CRI or CRA has a payment typed from the statement.
    operation:
      operation === "payment" &&
      !(segment === "corporate-debt" && kind === "securitized")
        ? "buy"
        : operation,
    asset: text(query, "asset"),
    date: linkDate(text(query, "date")),
    quantity: linkNumber(text(query, "quantity")),
    price: linkNumber(text(query, "price")),
    fees: linkNumber(text(query, "fees")),
    amount: linkNumber(text(query, "amount")),
    plan: oneOf(text(query, "plan"), ["PGBL", "VGBL"] as const),
    regime: oneOf(text(query, "regime"), REGIMES),
    bankProduct: oneOf(text(query, "product"), BANK_PRODUCTS),
    indexer: oneOf(text(query, "indexer"), INDEXERS),
    rate: linkNumber(text(query, "rate")),
    maturity: linkDate(text(query, "maturity")),
    daily: daily === "true" || daily === "1" ? true : undefined,
    payment: oneOf(text(query, "payment"), [
      "interest",
      "amortization",
    ] as const),
    portfolio: text(query, "portfolio"),
    account: text(query, "account"),
  }
  for (const key of Object.keys(link) as (keyof RegisterLink)[])
    if (link[key] === undefined) delete link[key]
  return link
}

/** Lower case, no accents, single spaces: how names are compared. */
export const plainText = (value: string) =>
  value
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(" ")

const digits = (value: string) => value.replace(/\D/g, "")

/** The same CNPJ, or a full one and its root (a bank is keyed by the root). */
const sameCnpj = (a: string, b: string) =>
  a === b ||
  (a.length === 8 && b.length === 14 && b.startsWith(a)) ||
  (b.length === 8 && a.length === 14 && a.startsWith(b))

/** The one item the address names: the one whose code (or CNPJ) is the
 * asset, else whose name is, else the only one that contains it. None when
 * several would do: the investor (or the agent) picks among them. */
export function matchAsset<T>(
  items: T[],
  asset: string,
  codes: (item: T) => (string | null | undefined)[],
  names: (item: T) => (string | null | undefined)[]
): T | null {
  const wanted = plainText(asset)
  const wantedDigits = digits(asset)
  const byCode = items.filter((item) =>
    codes(item).some(
      (code) =>
        !!code &&
        (plainText(code) === wanted ||
          (wantedDigits.length >= 8 && sameCnpj(digits(code), wantedDigits)))
    )
  )
  if (byCode.length === 1) return byCode[0]
  const byName = items.filter((item) =>
    names(item).some((name) => !!name && plainText(name) === wanted)
  )
  if (byName.length === 1) return byName[0]
  const containing = items.filter((item) =>
    names(item).some((name) => !!name && plainText(name).includes(wanted))
  )
  return containing.length === 1 ? containing[0] : null
}

/** The portfolio and platform the address names, by id or by name. */
export function linkPlace(
  link: Pick<RegisterLink, "portfolio" | "account">,
  portfolios: PortfolioItem[],
  accounts: InvestmentAccount[]
): { portfolioId?: number; accountId?: number } {
  const byIdOrName = <T extends { id: number }>(
    wanted: string | undefined,
    items: T[],
    names: (item: T) => (string | null | undefined)[]
  ) => {
    if (!wanted) return undefined
    const byId = items.find((item) => String(item.id) === wanted)
    if (byId) return byId.id
    return (
      matchAsset(
        items,
        wanted,
        () => [],
        (item) => names(item)
      )?.id ?? undefined
    )
  }
  return {
    portfolioId: byIdOrName(link.portfolio, portfolios, (item) => [item.name]),
    accountId: byIdOrName(link.account, accounts, (item) => [
      accountLabel(item),
      item.institution?.name,
      item.nickname,
      ...(item.institution?.aliases ?? []),
    ]),
  }
}

/** The address of a form filled with the link: what the help page shows. */
export function registerLinkHref(link: Partial<RegisterLink>): string {
  const query = new URLSearchParams()
  const set = (name: string, value: string | boolean | undefined) => {
    if (value !== undefined) query.set(name, String(value))
  }
  set("register", link.segment)
  if (link.segment === "funds" && link.product === "pension")
    set("product", "pension")
  if (link.segment === "corporate-debt" && link.kind === "securitized")
    set("kind", "securitized")
  if (link.segment === "bank-securities") set("product", link.bankProduct)
  set("operation", link.operation)
  set("asset", link.asset)
  set("date", link.date)
  set("quantity", link.quantity)
  set("price", link.price)
  set("fees", link.fees)
  set("amount", link.amount)
  set("plan", link.plan)
  set("regime", link.regime)
  set("indexer", link.indexer)
  set("rate", link.rate)
  set("maturity", link.maturity)
  set("daily", link.daily)
  set("payment", link.payment)
  set("portfolio", link.portfolio)
  set("account", link.account)
  return `/investments?${query.toString()}`
}
