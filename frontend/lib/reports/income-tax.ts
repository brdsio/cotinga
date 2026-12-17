import type { TaxIncome, TaxMonth, TaxPool } from "@/lib/api"
import { sumDecimals } from "@/lib/investments/position-summary"

const monthFormat = new Intl.DateTimeFormat("pt-BR", {
  month: "long",
  timeZone: "UTC",
})

/** "2026-06-01" -> "Junho". */
export function monthName(month: string) {
  const name = monthFormat.format(new Date(`${month}T00:00:00Z`))
  return name.charAt(0).toUpperCase() + name.slice(1)
}

export const poolLabels: Record<TaxPool, string> = {
  common: "Operações comuns",
  day_trade: "Day trade",
  fii: "FII e Fiagro",
}

/** What goes into each sheet, beside its name. */
export const poolContents: Record<TaxPool, string> = {
  common: "ações, ETF e BDR",
  day_trade: "compra e venda no mesmo dia e plataforma",
  fii: "fundos imobiliários e do agronegócio",
}

/** The same names inside a sentence. */
export const poolNames: Record<TaxPool, string> = {
  common: "operações comuns",
  day_trade: "day trade",
  fii: "FII e Fiagro",
}

export const categoryLabels: Record<string, string> = {
  stock: "Ação",
  etf: "ETF",
  bdr: "BDR",
  fii: "FII",
  fiagro: "Fiagro",
  exempt_fund: "FI-Infra",
  etf_rf: "ETF de renda fixa",
}

/** The instrument type `instrumentUnit` expects, from a tax category. */
export const categoryKinds: Record<string, string> = {
  stock: "STOCK",
  etf: "ETF",
  bdr: "BDR",
  fii: "FII",
  fiagro: "FIAGRO",
  exempt_fund: "FI_INFRA",
  etf_rf: "ETF",
}

export const incomeLabels: Record<TaxIncome["kind"], string> = {
  dividend: "Dividendos",
  income: "Rendimentos",
  jcp: "JCP",
  foreign: "Dividendos de BDR",
  fixed_income: "Aplicações financeiras",
  exempt_fixed_income: "LCI, LCA, CRI e CRA",
  pension_exclusive: "Previdência",
  pension_taxable: "Previdência",
}

export const isZero = (value: string | null | undefined) =>
  value == null || Number(value) === 0

/** "-304.20" -> "304.20": losses are named, not signed. */
export const magnitude = (value: string) =>
  value.startsWith("-") ? value.slice(1) : value

/** "0.15" -> "15%". */
export const rate = (value: string) =>
  `${(Number(value) * 100).toLocaleString("pt-BR")}%`

/** A month worth a row: a sale, a result, a tax or a DARF on its way. */
export function isActive(month: TaxMonth) {
  return (
    month.sales.length > 0 ||
    !isZero(month.result) ||
    !isZero(month.tax) ||
    !isZero(month.darf) ||
    !isZero(month.carried)
  )
}

/** The month's sales split by treatment, on the sales table's basis.
 *  Exempt: ações outside day trade in a month within the R$ 20 mil limit,
 *  and FI-Infra/FIP-IE. Everything else (BDR, ETF, FII, day trade) pays. */
export function salesByTreatment(month: TaxMonth) {
  const exempt = (sale: TaxMonth["sales"][number]) =>
    sale.category === "exempt_fund" ||
    (month.exempt && sale.category === "stock" && !sale.day_trade)
  return {
    exempt: sumDecimals(
      month.sales.filter(exempt).map((sale) => sale.sale_value)
    ),
    taxable: sumDecimals(
      month.sales.filter((sale) => !exempt(sale)).map((sale) => sale.sale_value)
    ),
  }
}

/** The month opened when the page loads: the latest one with sales. */
export function defaultMonth(months: TaxMonth[]) {
  return [...months].reverse().find((month) => month.sales.length > 0)?.month
}
