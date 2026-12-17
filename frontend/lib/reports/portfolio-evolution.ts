// Presentation of the portfolio's daily evolution: the backend computes every
// point and serves one period at a time (the period's points and the one
// before them); this picks what the strip shows and which answer covers a
// period already loaded.

export type EvolutionPoint = {
  day: string
  /** Cost of the units held, stepping with purchases and sales. */
  invested: string
  /**
   * Money put in and not taken out: purchases minus sales, distributions and
   * come-cotas since the first trade. The market value minus it is the result.
   */
  applied: string
  /** Units of the day times the day's close. */
  market_value: string
  purchases: string
  sales: string
  distributions: string
  /** Come-cotas funds withheld that day: tax out of the portfolio, like a sale. */
  taxes?: string
  /**
   * Tax a fund redemption made final that day (IR and IOF withheld, and the
   * come-cotas of the quotas redeemed): off the result, not the quota.
   */
  redemption_taxes?: string
  /** Market result since the first purchase (money in and out excluded). */
  result: string
  /** Starts at 1 on the first purchase; moves only with the market. */
  quota: string
}

export type PortfolioEvolution = {
  portfolio_id: number | null
  through: string
  /** The day the points start at; null when they go back to the first trade. */
  since?: string | null
  points: EvolutionPoint[]
  limitations: string[]
}

/** The ready-made periods of the period picker, in its order. */
export const PRESETS = [
  { value: "mtd", label: "No mês", name: "no mês" },
  { value: "ytd", label: "No ano", name: "no ano" },
  { value: "6m", label: "Últimos 6 meses", name: "nos últimos 6 meses" },
  { value: "12m", label: "Últimos 12 meses", name: "nos últimos 12 meses" },
  { value: "all", label: "Desde o início", name: "desde o início" },
] as const
export type Preset = (typeof PRESETS)[number]["value"]
/** The period the summary opens on, and the one its links leave out. */
export const DEFAULT_PRESET: Preset = "all"

/** The backend's periods; the summary asks for the whole history. */
export type Period = "1m" | "6m" | "12m" | "ytd" | "all"

/** A period by its first and last day (ISO dates). */
export type DateRange = { from: string; to: string }

/** What the summary shows: a ready-made period or two chosen days. */
export type Selection = { preset: Preset } | { range: DateRange }

/** The summary's views, as tabs: the money first, the quota's return second. */
export const VIEWS = [
  { value: "financial", label: "Evolução financeira" },
  { value: "portfolio", label: "Portfólio" },
] as const
export type View = (typeof VIEWS)[number]["value"]
/** The view the summary opens on, and the one its links leave out. */
export const DEFAULT_VIEW: View = "financial"

/** The view of the URL: `?view=portfolio`. */
export function evolutionView(view: string | undefined): View {
  return VIEWS.find((item) => item.value === view)?.value ?? DEFAULT_VIEW
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/

/** The period of the URL: `?period=ytd`, or `?period=custom&from=&to=`. */
export function evolutionSelection(
  period: string | undefined,
  from: string | undefined,
  to: string | undefined
): Selection {
  if (
    period === "custom" &&
    from &&
    to &&
    ISO_DAY.test(from) &&
    ISO_DAY.test(to) &&
    from <= to
  )
    return { range: { from, to } }
  const preset = PRESETS.find((item) => item.value === period)
  return { preset: preset?.value ?? DEFAULT_PRESET }
}

/**
 * The first day a ready-made period covers, ending on `through` (ISO); null
 * for "desde o início". The month and the year start on their first day.
 */
export function periodStart(through: string, preset: Preset): string | null {
  if (preset === "all") return null
  const [year, month, day] = through.split("-").map(Number)
  if (preset === "ytd") return `${year}-01-01`
  if (preset === "mtd") return `${through.slice(0, 7)}-01`
  const months = preset === "6m" ? 6 : 12
  const start = new Date(Date.UTC(year, month - 1 - months, day))
  // 31/03 minus one month is 28/02 (or 29/02), not 03/03.
  if (start.getUTCDate() !== day) start.setUTCDate(0)
  start.setUTCDate(start.getUTCDate() + 1)
  return start.toISOString().slice(0, 10)
}

/**
 * The days of a ready-made period, ending on the last point. It starts on
 * its base, the last session before the period: "no mês" on 01/12/2026 runs
 * from 30/11/2026, "no ano" from the last session of the year before.
 * "Desde o início" starts on the first purchase.
 */
export function presetRange(
  points: EvolutionPoint[],
  preset: Preset
): DateRange | null {
  const first = points[0]?.day
  const to = points.at(-1)?.day
  if (!first || !to) return null
  const start = periodStart(to, preset)
  if (start == null) return { from: first, to }
  let base: string | null = null
  for (const point of points) {
    if (point.day >= start) break
    base = point.day
  }
  return { from: base ?? first, to }
}

/** The points the server sends: the whole history, for the summary. */
export function evolutionPath(
  portfolioId: number | undefined,
  period: Period = "all"
): string {
  const query = new URLSearchParams({ period })
  if (portfolioId) query.set("portfolio_id", String(portfolioId))
  return `/api/portfolio/evolution?${query}`
}

/**
 * The points of a period and its base, the point it is measured from: the
 * close of the first day (`from`), so 30/11 to 31/12 is December's return.
 * From the first day of the history there is no base: the first purchase
 * and its day count.
 */
export function rangePoints(points: EvolutionPoint[], range: DateRange) {
  const shown = points.filter((point) => point.day <= range.to)
  if (!shown.length || range.from <= shown[0].day)
    return { base: null, points: shown }
  let index = shown.findIndex((point) => point.day > range.from)
  if (index === -1) index = shown.length
  return { base: shown[index - 1], points: shown.slice(index) }
}

/**
 * The strip of a period: the values at its end, the market result in it
 * (after the tax withheld on its redemptions, `redemptionTaxes`, which the
 * quota leaves out) and the change of the quota. The backend's running result is exact; only the
 * difference of two of them is taken here, for display.
 */
export function periodSummary(
  base: EvolutionPoint | null,
  points: EvolutionPoint[]
) {
  const last = points.at(-1)
  if (!last) return null
  return {
    day: last.day,
    marketValue: last.market_value,
    invested: last.invested,
    result: String(Number(last.result) - Number(base?.result ?? "0")),
    redemptionTaxes: String(
      points.reduce(
        (sum, point) => sum + Number(point.redemption_taxes ?? "0"),
        0
      )
    ),
    hasDistributions: points.some((point) => Number(point.distributions) !== 0),
    quotaReturn: Number(last.quota) / Number(base?.quota ?? "1") - 1,
  }
}

/**
 * The quota axis in return since the start: round percentage steps (1, 2,
 * 2,5 or 5 times a power of ten) that always include 0% (quota 1), as
 * quota values, and the decimals the step needs.
 */
export function returnAxis(
  values: (number | null | undefined)[],
  count = 4
): { domain: [number, number]; ticks: number[]; digits: number } {
  const returns = values
    .filter((value): value is number => value != null && Number.isFinite(value))
    .map((value) => value - 1)
  const low = Math.min(0, ...returns)
  const high = Math.max(0, ...returns)
  const raw = (high - low || 0.1) / Math.max(1, count)
  const power = 10 ** Math.floor(Math.log10(raw))
  const step =
    [1, 2, 2.5, 5, 10]
      .map((factor) => factor * power)
      .find((s) => s >= raw * (1 - 1e-9)) ?? 10 * power
  const first = Math.floor(low / step + 1e-9)
  const last = Math.ceil(high / step - 1e-9)
  const ticks = Array.from(
    { length: last - first + 1 },
    (_, index) => 1 + (first + index) * step
  )
  // Percent decimals: 2,5% needs one, 0,25% two.
  let digits = 0
  while (
    digits < 4 &&
    Math.abs(
      Math.round(step * 100 * 10 ** digits) - step * 100 * 10 ** digits
    ) > 1e-6
  )
    digits++
  return { domain: [ticks[0], ticks.at(-1)!], ticks, digits }
}

export type YearFlows = {
  year: number
  /**
   * What the investments made, money in and out left out (the change of the
   * running result, distributions included): January to December, the year
   * and since the first purchase. Null outside the history.
   */
  change: (number | null)[]
  /** Purchases minus sales, in the same columns. */
  flows: (number | null)[]
}

/**
 * What the investments made and the money put in and taken out, month by
 * month, by year and since the start: the money side of the monthly returns
 * table. Each month runs from the close of the month before; the first month
 * from zero. Latest year first.
 */
export function monthlyFlows(points: EvolutionPoint[]): YearFlows[] {
  if (!points.length) return []
  // The running result at the end of each month, and purchases minus sales in it.
  const closes = new Map<string, number>()
  const net = new Map<string, number>()
  for (const point of points) {
    const month = point.day.slice(0, 7)
    closes.set(month, Number(point.result))
    net.set(
      month,
      (net.get(month) ?? 0) + Number(point.purchases) - Number(point.sales)
    )
  }
  const key = (year: number, month: number) =>
    `${year}-${String(month).padStart(2, "0")}`
  const first = points[0].day.slice(0, 7)
  const firstYear = Number(first.slice(0, 4))
  const lastYear = Number(points.at(-1)!.day.slice(0, 4))
  // The close before a month: zero before the first one.
  const closeBefore = (year: number, month: number) => {
    const previous = month > 1 ? key(year, month - 1) : key(year - 1, 12)
    return previous < first ? 0 : (closes.get(previous) ?? null)
  }
  let cumulativeFlows = 0
  const years: YearFlows[] = []
  for (let year = firstYear; year <= lastYear; year++) {
    const months = Array.from({ length: 12 }, (_, index) => index + 1)
    const change = months.map((month) => {
      const close = closes.get(key(year, month))
      const before = closeBefore(year, month)
      return close == null || before == null ? null : close - before
    })
    const flows = months.map((month) => net.get(key(year, month)) ?? null)
    const ends = months.filter((month) => closes.has(key(year, month)))
    if (!ends.length) continue
    const end = closes.get(key(year, ends.at(-1)!))!
    const yearFlows = flows.reduce<number>(
      (sum, value) => sum + (value ?? 0),
      0
    )
    cumulativeFlows += yearFlows
    years.push({
      year,
      change: [...change, end - (closeBefore(year, ends[0]) ?? 0), end],
      flows: [...flows, yearFlows, cumulativeFlows],
    })
  }
  return years.reverse()
}
