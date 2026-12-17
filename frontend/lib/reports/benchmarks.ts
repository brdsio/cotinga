// Benchmarks as comparison lines: the backend stores and serves them; this
// only lines them up with a chart's days, for display.

import type { Schema } from "@/lib/api-schema"

export type BenchmarkSeries = Schema["BenchmarkSeries"]
/** The codes the backend serves (`benchmarks.CODES`), from its schema. */
export type BenchmarkCode = BenchmarkSeries["code"]

export type Benchmarks = Schema["BenchmarksResponse"]

export type Benchmark = {
  code: BenchmarkCode
  label: string
  group: string
  color: string
  dash: string
  /** Days behind the chart's end before the line reads as stale. */
  staleDays?: number
  /** Reinvests distributions (a price chart has none). */
  reinvests?: boolean
}

// Five grays: the darkest is the portfolio's own line; dashes tell the
// benchmarks apart.
const DASH = "6 3"
const DOT = "1 3"
const DASH_DOT = "8 3 2 3"
const LONG = "12 4"
const SHORT = "3 3"

/** In the menu's order, by group. */
export const BENCHMARKS: Benchmark[] = [
  {
    code: "cdi",
    label: "CDI",
    group: "Juros e inflação",
    color: "var(--chart-3)",
    dash: DASH,
  },
  {
    code: "ipca",
    label: "IPCA",
    group: "Juros e inflação",
    color: "var(--chart-2)",
    dash: DASH,
    // Published around the 10th of the next month.
    staleDays: 45,
  },
  {
    code: "ibov",
    label: "Ibovespa",
    group: "Bolsa",
    color: "var(--chart-4)",
    dash: DOT,
    reinvests: true,
  },
  {
    code: "smll",
    label: "Small Caps",
    group: "Bolsa",
    color: "var(--chart-3)",
    dash: DOT,
    reinvests: true,
  },
  {
    code: "ifix",
    label: "IFIX",
    group: "Bolsa",
    color: "var(--chart-2)",
    dash: DOT,
    reinvests: true,
  },
  {
    code: "imab",
    label: "IMA-B",
    group: "Renda fixa",
    color: "var(--chart-4)",
    dash: DASH_DOT,
  },
  {
    code: "imab5",
    label: "IMA-B 5",
    group: "Renda fixa",
    color: "var(--chart-3)",
    dash: DASH_DOT,
  },
  {
    code: "imab5p",
    label: "IMA-B 5+",
    group: "Renda fixa",
    color: "var(--chart-2)",
    dash: DASH_DOT,
  },
  {
    code: "irfm",
    label: "IRF-M",
    group: "Renda fixa",
    color: "var(--chart-4)",
    dash: LONG,
  },
  {
    code: "spx",
    label: "S&P 500",
    group: "Exterior",
    color: "var(--chart-4)",
    dash: SHORT,
    reinvests: true,
  },
  {
    code: "spx_brl",
    label: "S&P 500 em R$",
    group: "Exterior",
    color: "var(--chart-3)",
    dash: SHORT,
    reinvests: true,
  },
  {
    code: "usd",
    label: "Dólar",
    group: "Exterior",
    color: "var(--chart-2)",
    dash: LONG,
  },
]

/** Shown until the investor picks others. */
export const DEFAULT_BENCHMARKS: BenchmarkCode[] = ["cdi"]

/** What a chart opens on: CDI and, for an asset, its market's index: the
 * Ibovespa for a stock or an equity fund, IFIX for a real estate fund. */
export function defaultBenchmarks(
  instrumentType?: string | null,
  classification?: string | null
): BenchmarkCode[] {
  if (instrumentType === "FII") return ["cdi", "ifix"]
  if (
    instrumentType === "STOCK" ||
    ((instrumentType === "FUND" || instrumentType === "PENSION_FUND") &&
      classification === "Ações")
  )
    return ["cdi", "ibov"]
  return DEFAULT_BENCHMARKS
}

/** The menu's groups, in order. */
export function benchmarkGroups() {
  const groups: { name: string; items: Benchmark[] }[] = []
  for (const item of BENCHMARKS) {
    const group = groups.find((entry) => entry.name === item.group)
    if (group) group.items.push(item)
    else groups.push({ name: item.group, items: [item] })
  }
  return groups
}

/** The chart container's entry for each benchmark line. */
export function benchmarkChartConfig() {
  return Object.fromEntries(
    BENCHMARKS.map((item) => [
      item.code,
      { label: item.label, color: item.color },
    ])
  )
}

/** "A, B e C". */
export function listLabels(labels: string[]) {
  return labels.length < 2
    ? (labels[0] ?? "")
    : `${labels.slice(0, -1).join(", ")} e ${labels.at(-1)}`
}

/**
 * Each day's change of a benchmark since `base` (0.05 is 5%), from the
 * last value on or before the day: a holiday carries the session before.
 * Null before the first value and after the last stored session (`through`):
 * a source that stopped updating must not read as a flat market.
 */
export function benchmarkChanges(
  series: BenchmarkSeries | undefined,
  days: string[],
  base: string
): (number | null)[] {
  const points = series?.points ?? []
  const at = (day: string) => {
    let low = 0
    let high = points.length - 1
    let found = -1
    while (low <= high) {
      const middle = (low + high) >> 1
      if (points[middle].day <= day) {
        found = middle
        low = middle + 1
      } else high = middle - 1
    }
    return found < 0 ? null : Number(points[found].value)
  }
  // A base before the first value (or on a holiday at the start of the
  // download) is measured from the first value.
  const start = at(base) ?? (points.length ? Number(points[0].value) : null)
  const through = series?.through ?? points.at(-1)?.day
  return days.map((day) => {
    if (through == null || day > through) return null
    const value = at(day)
    return value == null || !start ? null : value / start - 1
  })
}

/** Days from one ISO date to another. */
export function daysBetween(from: string, to: string) {
  return Math.round(
    (Date.parse(`${to}T12:00:00Z`) - Date.parse(`${from}T12:00:00Z`)) /
      86_400_000
  )
}
