import type { Position } from "@/lib/api"
import type { Schema } from "@/lib/api-schema"

// API decimals stay exact during sums and subtraction. Conversion to Number
// is reserved for the percentage ratio and display, never intermediate totals.
function decimalParts(value: string) {
  const [mantissa, exponent = "0"] = value.toLowerCase().split("e")
  const [integer, fraction = ""] = mantissa.split(".")
  const scale = fraction.length - Number(exponent)
  const units = BigInt(`${integer}${fraction}`)
  return scale < 0
    ? { units: units * BigInt(10) ** BigInt(-scale), scale: 0 }
    : { units, scale }
}

function scaleUnits(value: ReturnType<typeof decimalParts>, scale: number) {
  return value.units * BigInt(10) ** BigInt(scale - value.scale)
}

function addDecimals(left: string, right: string, subtract = false) {
  const a = decimalParts(left)
  const b = decimalParts(right)
  const scale = Math.max(a.scale, b.scale)
  const units =
    scaleUnits(a, scale) + scaleUnits(b, scale) * BigInt(subtract ? -1 : 1)
  const negative = units < BigInt(0)
  const digits = (negative ? -units : units).toString().padStart(scale + 1, "0")
  return `${negative ? "-" : ""}${scale ? `${digits.slice(0, -scale)}.${digits.slice(-scale)}` : digits}`
}

/** Diferença exata de decimais vindos da API, sem passar por Number. */
export function subtractDecimals(left: string, right: string) {
  return addDecimals(left, right, true)
}

/** Soma exata de decimais vindos da API, sem passar por Number. */
export function sumDecimals(values: string[]) {
  return values.reduce((sum, value) => addDecimals(sum, value), "0")
}

export function compareDecimalValues(left: string, right: string) {
  const a = decimalParts(left)
  const b = decimalParts(right)
  const scale = Math.max(a.scale, b.scale)
  const difference = scaleUnits(a, scale) - scaleUnits(b, scale)
  return difference < BigInt(0) ? -1 : difference > BigInt(0) ? 1 : 0
}

/** The time-weighted return of investments together: a strip's percentage. */
export type GroupReturns = Schema["GroupReturnsResponse"]

export function groupReturnsPath(
  instrumentIds: number[],
  portfolioId?: number
) {
  const query = new URLSearchParams()
  if (portfolioId) query.set("portfolio_id", String(portfolioId))
  for (const id of instrumentIds) query.append("instrument_id", String(id))
  return `/api/portfolio/returns?${query}`
}

export function summarizePositionResults(positions: Position[]) {
  if (
    !positions.length ||
    positions.some((position) => position.currency !== "BRL")
  ) {
    return { result: null, percentage: null, distributions: null }
  }
  let result = "0"
  let purchases = "0"
  let distributions = "0"
  let complete = true
  for (const position of positions) {
    if (position.distributions_accounted == null)
      return { result: null, percentage: null, distributions: null }
    distributions = addDecimals(distributions, position.distributions_accounted)
    if (position.economic_result == null || position.net_purchases == null) {
      complete = false
      continue
    }
    result = addDecimals(result, position.economic_result)
    purchases = addDecimals(purchases, position.net_purchases)
  }
  return {
    result: complete ? result : null,
    percentage:
      complete && compareDecimalValues(purchases, "0") > 0
        ? Number(result) / Number(purchases)
        : null,
    distributions,
  }
}

export function positionQuote(position: Position) {
  const current = position.current_price != null
  return {
    price: current ? position.current_price : position.last_close,
    marketValue: current
      ? position.current_market_value
      : position.market_value,
    reference: current
      ? position.current_price_time
      : position.last_trading_date,
    current,
  }
}

export type PositionSort = {
  field:
    | "economic_result"
    | "ticker"
    | "quantity"
    | "acquisition_cost"
    | "market_value"
    | "daily_change_percentage"
    | "portfolio_weight"
  direction: "ascending" | "descending"
}

export function sortPositions(positions: Position[], sort: PositionSort) {
  const summary =
    sort.field === "portfolio_weight" ? summarizePositions(positions) : null
  const weightAvailable =
    summary != null &&
    summary.excluded === 0 &&
    summary.marketValue != null &&
    compareDecimalValues(summary.marketValue, "0") > 0
  return [...positions].sort((left, right) => {
    const tie =
      left.ticker.localeCompare(right.ticker, "pt-BR", { numeric: true }) ||
      left.instrument_id - right.instrument_id
    const direction = sort.direction === "ascending" ? 1 : -1
    if (sort.field === "economic_result") {
      const a = left.economic_result
      const b = right.economic_result
      if (a == null) return b == null ? tie : 1
      if (b == null) return -1
      return direction * compareDecimalValues(a, b) || tie
    }
    if (sort.field === "daily_change_percentage") {
      const a = left.daily_change_percentage
      const b = right.daily_change_percentage
      if (a == null) return b == null ? tie : 1
      if (b == null) return -1
      return direction * compareDecimalValues(a, b) || tie
    }
    if (sort.field === "portfolio_weight" && !weightAvailable) return tie
    const leftMarketValue = positionQuote(left).marketValue
    const rightMarketValue = positionQuote(right).marketValue
    // Keep unavailable positions last, including when another column is active.
    if (leftMarketValue == null) return rightMarketValue == null ? tie : 1
    if (rightMarketValue == null) return -1
    if (sort.field === "ticker") return direction * tie
    // All portfolio weights share the same positive denominator.
    const byMarketValue =
      sort.field === "market_value" || sort.field === "portfolio_weight"
    const a = byMarketValue
      ? leftMarketValue
      : left[sort.field as "quantity" | "acquisition_cost"]
    const b = byMarketValue
      ? rightMarketValue
      : right[sort.field as "quantity" | "acquisition_cost"]
    return direction * compareDecimalValues(a, b) || tie
  })
}

export function summarizePositions(positions: Position[]) {
  // There is no exchange-rate data: amounts in other currencies cannot be
  // included in a BRL summary without inventing a conversion.
  if (
    !positions.length ||
    positions.some((position) => position.currency !== "BRL")
  ) {
    return {
      acquisitionCost: null,
      totalAcquisitionCost: null,
      marketValue: null,
      result: null,
      percentage: null,
      excluded: 0,
    }
  }
  const totalAcquisitionCost = positions.reduce(
    (sum, position) => addDecimals(sum, position.acquisition_cost),
    "0"
  )
  let marketValue = "0"
  let quotedCost = "0"
  let included = 0
  for (const position of positions) {
    const quote = positionQuote(position)
    if (quote.price == null || quote.marketValue == null) continue
    marketValue = addDecimals(marketValue, quote.marketValue)
    quotedCost = addDecimals(quotedCost, position.acquisition_cost)
    included++
  }
  const result = included ? addDecimals(marketValue, quotedCost, true) : null
  return {
    acquisitionCost: included ? quotedCost : null,
    totalAcquisitionCost,
    marketValue: included ? marketValue : null,
    result,
    percentage:
      result != null && compareDecimalValues(quotedCost, "0") > 0
        ? Number(result) / Number(quotedCost)
        : null,
    excluded: positions.length - included,
  }
}

/** A group's row (bank titles of one issuer, indexer and rate): the sums of
 * its titles; the day's change over what they were worth the day before. */
export function mergeOpen(rows: Position[], name: string): Position {
  const sum = (values: (string | null)[]) =>
    values.some((value) => value == null)
      ? null
      : sumDecimals(values as string[])
  // A title applied or redeemed since the day before has no change: the row
  // shows the others'. One that lacks its price leaves the sum unknown.
  const unknown = rows.some(
    (item) => item.daily_change == null && item.daily_change_applies
  )
  const changed = unknown
    ? []
    : rows.filter(
        (item) => item.daily_change != null && item.market_value != null
      )
  const change = changed.length
    ? sumDecimals(changed.map((item) => item.daily_change!))
    : null
  const before = changed.length
    ? sumDecimals(
        changed.map((item) =>
          subtractDecimals(item.market_value!, item.daily_change!)
        )
      )
    : null
  const value = sum(rows.map((item) => item.market_value))
  return {
    ...rows[0],
    instrument_id: -rows[0].instrument_id,
    ticker: name,
    name,
    acquisition_cost: sumDecimals(rows.map((item) => item.acquisition_cost)),
    market_value: value,
    last_close: value,
    current_price: null,
    current_market_value: null,
    economic_result: sum(rows.map((item) => item.economic_result)),
    net_purchases: sumDecimals(rows.map((item) => item.net_purchases)),
    distributions_accounted: sumDecimals(
      rows.map((item) => item.distributions_accounted)
    ),
    daily_change: change,
    daily_change_percentage:
      change != null && before != null && Number(before) > 0
        ? String(Number(change) / Number(before))
        : null,
    daily_change_date: changed[0]?.daily_change_date ?? null,
    daily_change_applies: unknown || changed.length > 0,
    group_key: null,
    group_name: null,
    group_member_name: null,
  }
}
