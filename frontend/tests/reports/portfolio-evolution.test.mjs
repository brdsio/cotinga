import assert from "node:assert/strict"
import test from "node:test"
import {
  evolutionSelection,
  monthlyFlows,
  periodStart,
  periodSummary,
  presetRange,
  rangePoints,
} from "../../lib/reports/portfolio-evolution.ts"

const point = (day, overrides = {}) => ({
  day,
  invested: "0",
  applied: "0",
  market_value: "0",
  purchases: "0",
  sales: "0",
  distributions: "0",
  result: "0",
  quota: "1",
  ...overrides,
})

test("ready-made periods start on their first day", () => {
  assert.equal(periodStart("2026-11-20", "6m"), "2026-05-21")
  assert.equal(periodStart("2026-11-20", "12m"), "2025-11-21")
  assert.equal(periodStart("2026-11-20", "mtd"), "2026-11-01")
  assert.equal(periodStart("2026-11-20", "ytd"), "2026-01-01")
  assert.equal(periodStart("2026-11-20", "all"), null)
  assert.deepEqual(evolutionSelection("bogus"), { preset: "all" })
  assert.deepEqual(evolutionSelection(undefined), { preset: "all" })
  assert.deepEqual(evolutionSelection("ytd"), { preset: "ytd" })
})

test("the month and the year run from the last session before them", () => {
  const points = [
    point("2025-11-28"),
    point("2025-12-30"),
    point("2026-10-30"), // 31/10/2026 is a Saturday.
    point("2026-11-03"),
    point("2026-11-20"),
  ]
  assert.deepEqual(presetRange(points, "mtd"), {
    from: "2026-10-30",
    to: "2026-11-20",
  })
  assert.deepEqual(presetRange(points, "ytd"), {
    from: "2025-12-30",
    to: "2026-11-20",
  })
  assert.deepEqual(presetRange(points, "12m"), {
    from: "2025-11-28",
    to: "2026-11-20",
  })
  assert.deepEqual(presetRange(points, "all"), {
    from: "2025-11-28",
    to: "2026-11-20",
  })
  // A history that starts inside the period starts on its first day.
  assert.deepEqual(presetRange(points.slice(3), "ytd"), {
    from: "2026-11-03",
    to: "2026-11-20",
  })
})

test("the user's example: R$ 100 mil, worth 101, plus 100, worth 202", () => {
  const points = [
    point("2025-01-02", {
      invested: "100000",
      market_value: "100000",
      purchases: "100000",
    }),
    point("2025-01-03", {
      invested: "100000",
      market_value: "101000",
      result: "1000",
      quota: "1.01",
    }),
    point("2025-01-06", {
      invested: "200000",
      market_value: "202000",
      purchases: "100000",
      result: "2000",
      quota: "1.015024875621890547",
    }),
  ]
  const all = periodSummary(null, points)
  assert.equal(all.result, "2000")
  assert.equal(all.marketValue, "202000")
  assert.equal(all.invested, "200000")
  // From the first day there is no base: the first purchase counts.
  const { base, points: whole } = rangePoints(points, {
    from: "2025-01-02",
    to: "2025-01-06",
  })
  assert.equal(base, null)
  assert.equal(whole.length, 3)
  // Only the last day: measured from the close of the day before it.
  const { base: before, points: last } = rangePoints(points, {
    from: "2025-01-03",
    to: "2025-01-06",
  })
  assert.equal(before.day, "2025-01-03")
  const tail = periodSummary(before, last)
  assert.equal(tail.result, "1000")
  assert.ok(Math.abs(tail.quotaReturn - 1000 / 201000) < 1e-12)
})

test("sales and distributions count as money taken out", () => {
  const points = [
    point("2025-01-02", {
      invested: "1000",
      market_value: "1000",
      purchases: "1000",
    }),
    point("2025-01-03", {
      sales: "1100",
      distributions: "10",
      result: "110",
      quota: "1.11",
    }),
  ]
  const summary = periodSummary(null, points)
  assert.equal(summary.result, "110")
  assert.equal(summary.hasDistributions, true)
  assert.equal(summary.redemptionTaxes, "0")
})

test("the tax of a redemption is told apart from the result", () => {
  const points = [
    point("2025-01-02", { result: "100", quota: "1.1" }),
    point("2025-01-03", {
      result: "40",
      redemption_taxes: "60",
      quota: "1.1",
    }),
  ]
  const summary = periodSummary(points[0], points.slice(1))
  assert.equal(summary.result, "-60")
  assert.equal(summary.redemptionTaxes, "60")
  assert.equal(summary.quotaReturn, 0)
})

test("the quota axis steps in round returns and includes zero", async () => {
  const { returnAxis } =
    await import("../../lib/reports/portfolio-evolution.ts")
  const axis = returnAxis([1, 0.93, 2.7, null, 1.9])
  assert.deepEqual(
    axis.ticks.map((tick) => Math.round((tick - 1) * 1000) / 10),
    [-50, 0, 50, 100, 150, 200]
  )
  assert.equal(axis.digits, 0)
  assert.deepEqual(axis.domain, [axis.ticks[0], axis.ticks.at(-1)])
  const flat = returnAxis([1, 1.01, 1.03])
  assert.deepEqual(
    flat.ticks.map((tick) => Math.round((tick - 1) * 10000) / 100),
    [0, 1, 2, 3]
  )
  assert.equal(returnAxis([1, 1.09]).digits, 1)
})

test("a chosen period runs from the close of its first day", () => {
  const points = [
    point("2026-01-02", { quota: "1" }),
    point("2026-01-05", { quota: "1.1" }),
    point("2026-01-06", { quota: "1.2" }),
    point("2026-01-07", { quota: "1.32" }),
  ]
  const { base, points: shown } = rangePoints(points, {
    from: "2026-01-05",
    to: "2026-01-07",
  })
  assert.equal(base.day, "2026-01-05")
  assert.deepEqual(
    shown.map((item) => item.day),
    ["2026-01-06", "2026-01-07"]
  )
  assert.ok(Math.abs(periodSummary(base, shown).quotaReturn - 0.2) < 1e-9)
  // A weekend as the first day: the session before it is the base.
  assert.equal(
    rangePoints(points, { from: "2026-01-03", to: "2026-01-07" }).base.day,
    "2026-01-02"
  )
  assert.deepEqual(evolutionSelection("custom", "2026-01-03", "2026-01-06"), {
    range: { from: "2026-01-03", to: "2026-01-06" },
  })
  assert.deepEqual(evolutionSelection("custom", "2026-01-06", "2026-01-03"), {
    preset: "all",
  })
  assert.deepEqual(evolutionSelection("custom", "03/01/2026", "2026-01-06"), {
    preset: "all",
  })
})

test("the money table: what the investments made and purchases minus sales by month", () => {
  const years = monthlyFlows([
    // Bought 1.000 in November, worth 1.050 at its end: made 50.
    point("2025-11-27", { purchases: "1000", market_value: "1000" }),
    point("2025-11-28", { market_value: "1050", result: "50" }),
    // December: bought 500 more, worth 1.600: made 50 more.
    point("2025-12-30", {
      purchases: "500",
      market_value: "1600",
      result: "100",
    }),
    // January: sold 300, worth 1.250: lost 50. February: worth 1.300.
    point("2026-01-30", { sales: "300", market_value: "1250", result: "50" }),
    point("2026-02-27", { market_value: "1300", result: "100" }),
  ])
  assert.deepEqual(
    years.map((year) => year.year),
    [2026, 2025]
  )
  const [y2026, y2025] = years
  // Purchases and sales stay out of the change; the first month starts from
  // zero and months outside the history are empty.
  assert.deepEqual(y2025.change, [...Array(10).fill(null), 50, 50, 100, 100])
  assert.deepEqual(y2025.flows, [
    ...Array(10).fill(null),
    1000,
    500,
    1500,
    1500,
  ])
  assert.deepEqual(y2026.change, [-50, 50, ...Array(10).fill(null), 0, 100])
  // A month without trades shows zero; the cumulative adds every year.
  assert.deepEqual(y2026.flows, [-300, 0, ...Array(10).fill(null), -300, 1200])
})
