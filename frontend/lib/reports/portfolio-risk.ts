// Risk and monthly returns of the portfolio's quota, for display: the
// backend serves one point per B3 session, so 252 points are a year.

/** Sessions in a year: the window of the rolling volatility and Sharpe. */
export const ROLLING_DAYS = 252

export type RiskPoint = {
  day: string
  /** Below the highest quota so far (-0.1 is 10% under it); 0 at a peak. */
  drawdown: number
  /** Annualized standard deviation of the last 252 daily returns. */
  volatility: number | null
  /** Return of the last 252 sessions above the risk-free, over the volatility. */
  sharpe: number | null
}

/** Whether the quota has a full window for the rolling series. */
export function hasRollingWindow(points: number) {
  return points > ROLLING_DAYS
}

/**
 * Drawdown, rolling volatility and rolling Sharpe of each day. `riskFree` is
 * an index level (the CDI) on the same days; null where it is missing.
 */
export function riskSeries(
  days: string[],
  quotas: number[],
  riskFree: (number | null)[] = []
): RiskPoint[] {
  let peak = -Infinity
  let sum = 0
  let squares = 0
  const returns: number[] = []
  return days.map((day, index) => {
    const quota = quotas[index]
    peak = Math.max(peak, quota)
    if (index > 0) {
      const change = quota / quotas[index - 1] - 1
      returns.push(change)
      sum += change
      squares += change * change
      if (returns.length > ROLLING_DAYS) {
        const old = returns[returns.length - 1 - ROLLING_DAYS]
        sum -= old
        squares -= old * old
      }
    }
    let volatility: number | null = null
    let sharpe: number | null = null
    if (index >= ROLLING_DAYS) {
      const n = ROLLING_DAYS
      const variance = Math.max(0, (squares - (sum * sum) / n) / (n - 1))
      volatility = Math.sqrt(variance * ROLLING_DAYS)
      const start = riskFree[index - ROLLING_DAYS]
      const end = riskFree[index]
      if (volatility > 1e-9 && start != null && end != null && start > 0) {
        const excess =
          quota / quotas[index - ROLLING_DAYS] - 1 - (end / start - 1)
        sharpe = excess / volatility
      }
    }
    return {
      day,
      drawdown: peak > 0 ? quota / peak - 1 : 0,
      volatility,
      sharpe,
    }
  })
}

export type YearReturns = {
  year: number
  /** January to December; null outside the history or without a level. */
  months: (number | null)[]
  /** The year's return, from the end of the year before (or the start). */
  total: number | null
  /** From the first day of the history to the end of this year. */
  cumulative: number | null
}

/**
 * Returns by month, year and since the start of a level series (the quota,
 * or an index lined up with the same days). Each month runs from the last
 * day of the month before, so every series is measured on the same days;
 * the first month starts on the first day. Latest year first.
 */
export function monthlyReturns(
  days: string[],
  levels: (number | null)[]
): YearReturns[] {
  if (!days.length) return []
  // The last index of each month and of each year.
  const monthEnds = new Map<string, number>()
  const yearEnds = new Map<number, number>()
  days.forEach((day, index) => {
    monthEnds.set(day.slice(0, 7), index)
    yearEnds.set(Number(day.slice(0, 4)), index)
  })
  const first = levels[0]
  const change = (from: number | null, to: number | null) =>
    from == null || to == null || !(from > 0) ? null : to / from - 1
  const years = [...yearEnds.keys()]
  return years
    .map((year) => {
      const months = Array.from({ length: 12 }, (_, month) => {
        const key = `${year}-${String(month + 1).padStart(2, "0")}`
        const end = monthEnds.get(key)
        if (end == null) return null
        const before = month
          ? (monthEnds.get(`${year}-${String(month).padStart(2, "0")}`) ?? null)
          : (monthEnds.get(`${year - 1}-12`) ?? null)
        return change(levels[before ?? 0], levels[end])
      })
      const end = yearEnds.get(year)!
      const before = yearEnds.get(year - 1)
      return {
        year,
        months,
        total: change(levels[before ?? 0], levels[end]),
        cumulative: change(first, levels[end]),
      }
    })
    .reverse()
}

/**
 * The portfolio's return against a benchmark's, by the market's convention:
 * over the CDI, compounded ("CDI +": the x in (1 + CDI) × (1 + x) =
 * (1 + portfolio), how a rate "CDI + x%" is quoted); over an index such as
 * the Ibovespa, the plain difference in percentage points ("vs. Ibovespa").
 * Neither blows up on a month of CDI near zero, as a ratio ("% do CDI") does.
 */
export function compareReturn(
  portfolio: number | null,
  benchmark: number | null,
  compounded = false
): number | null {
  if (portfolio == null || benchmark == null) return null
  if (!compounded) return portfolio - benchmark
  return 1 + benchmark > 0 ? (1 + portfolio) / (1 + benchmark) - 1 : null
}

/**
 * The comparison row of a benchmark, by year: January to December, the year
 * and since the start. Both sides are measured up to the benchmark's last
 * day (the CDI arrives the next morning), never over different days.
 */
export function compareYears(
  days: string[],
  quotas: number[],
  levels: (number | null)[],
  compounded = false
): Map<number, (number | null)[]> {
  let end = levels.length - 1
  while (end >= 0 && levels[end] == null) end--
  const cut = Math.min(end + 1, days.length)
  const portfolio = monthlyReturns(days.slice(0, cut), quotas.slice(0, cut))
  const benchmark = monthlyReturns(days.slice(0, cut), levels.slice(0, cut))
  return new Map(
    portfolio.map((year, index) => {
      const other = benchmark[index]
      const mine = [...year.months, year.total, year.cumulative]
      const theirs = [...other.months, other.total, other.cumulative]
      return [
        year.year,
        mine.map((value, column) =>
          compareReturn(value, theirs[column], compounded)
        ),
      ]
    })
  )
}
