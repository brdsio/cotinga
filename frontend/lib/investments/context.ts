import type { PositionSort } from "@/lib/investments/position-summary"

export function positiveId(value: string | undefined) {
  if (!value || !/^\d+$/.test(value)) return undefined
  const id = Number(value)
  return Number.isSafeInteger(id) && id > 0 ? id : undefined
}

export function walletSort(field?: string, direction?: string): PositionSort {
  return {
    field:
      field === "economic_result" ||
      field === "ticker" ||
      field === "market_value" ||
      field === "daily_change_percentage" ||
      field === "portfolio_weight"
        ? field
        : "market_value",
    direction: direction === "ascending" ? "ascending" : "descending",
  }
}

export function walletQuery(
  portfolioId: number | undefined,
  sort: PositionSort
) {
  const query = new URLSearchParams({
    sort: sort.field,
    direction: sort.direction,
  })
  if (portfolioId) query.set("portfolio_id", String(portfolioId))
  return query.toString()
}

import type { Crumb } from "@/components/shell/investment-navigation"

const closedSortFields = [
  "ticker",
  "opened_on",
  "closed_on",
  "result",
  "distributions",
  "taxes",
] as const
export type ClosedSort = {
  field: (typeof closedSortFields)[number]
  direction: "ascending" | "descending"
}

/** The closed table's order from the URL, as the wallet keeps its own. */
export function closedSort(field?: string, direction?: string): ClosedSort {
  return {
    field: closedSortFields.find((item) => item === field) ?? "result",
    direction: direction === "ascending" ? "ascending" : "descending",
  }
}

/** The portfolio and the closed table's order, carried to an investment and back. */
export function closedQuery(
  portfolioId: number | undefined,
  sort?: ClosedSort
) {
  const query = new URLSearchParams(
    sort ? { sort: sort.field, direction: sort.direction } : {}
  )
  if (portfolioId) query.set("portfolio_id", String(portfolioId))
  return query.toString()
}

/** The closed positions page, keeping the portfolio and the order being viewed. */
export function closedPositionsHref(
  portfolioId: number | undefined,
  sort?: ClosedSort
) {
  const query = closedQuery(portfolioId, sort)
  return `/investments/closed${query ? `?${query}` : ""}`
}

/**
 * The portfolio crumb below "Investimentos". Like the wallet's switcher, it only
 * shows up when there is more than one portfolio.
 */
export function portfolioTrail(
  portfolios: { id: number; name: string }[],
  portfolioId: number | undefined,
  href: string
): Crumb[] {
  if (portfolios.length < 2) return []
  const name = portfolioId
    ? portfolios.find((item) => item.id === portfolioId)?.name
    : "Todos"
  return name ? [{ name, href }] : []
}
