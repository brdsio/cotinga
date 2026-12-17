import assert from "node:assert/strict"
import test from "node:test"
import {
  ROLLING_DAYS,
  compareReturn,
  compareYears,
  hasRollingWindow,
  monthlyReturns,
  riskSeries,
} from "../../lib/reports/portfolio-risk.ts"

const close = (actual, expected) =>
  assert.ok(Math.abs(actual - expected) < 1e-9, `${actual} is not ${expected}`)

test("drawdown is measured from the highest quota so far", () => {
  const points = riskSeries(
    ["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"],
    [1, 1.2, 0.9, 1.3]
  )
  assert.deepEqual(
    points.map((point) => point.drawdown),
    [0, 0, 0.9 / 1.2 - 1, 0]
  )
  assert.ok(points.every((point) => point.volatility == null))
})

test("rolling series need a full window of 252 returns", () => {
  assert.equal(hasRollingWindow(ROLLING_DAYS), false)
  assert.equal(hasRollingWindow(ROLLING_DAYS + 1), true)
  // Alternating +1% and -1%: the volatility is constant once the window is full.
  const quotas = [1]
  for (let index = 1; index <= ROLLING_DAYS + 10; index++)
    quotas.push(quotas[index - 1] * (index % 2 ? 1.01 : 0.99))
  const days = quotas.map((_, index) => `day-${index}`)
  const cdi = quotas.map((_, index) => 1.0004 ** index)
  const points = riskSeries(days, quotas, cdi)
  assert.equal(points[ROLLING_DAYS - 1].volatility, null)
  const returns = quotas
    .slice(1, ROLLING_DAYS + 1)
    .map((quota, index) => quota / quotas[index] - 1)
  const mean = returns.reduce((a, b) => a + b, 0) / returns.length
  const variance =
    returns.reduce((a, b) => a + (b - mean) ** 2, 0) / (returns.length - 1)
  close(points[ROLLING_DAYS].volatility, Math.sqrt(variance * ROLLING_DAYS))
  const last = points.at(-1)
  const excess =
    quotas.at(-1) / quotas.at(-1 - ROLLING_DAYS) -
    1 -
    (cdi.at(-1) / cdi.at(-1 - ROLLING_DAYS) - 1)
  close(last.sharpe, excess / last.volatility)
  // Without the CDI there is no Sharpe, only the volatility.
  assert.equal(riskSeries(days, quotas).at(-1).sharpe, null)
})

test("monthly returns chain from the end of the month before", () => {
  const days = ["2025-11-10", "2025-11-28", "2025-12-30", "2026-01-30"]
  const years = monthlyReturns(days, [1, 1.1, 1.21, 1.21 * 0.9])
  assert.deepEqual(
    years.map((year) => year.year),
    [2026, 2025]
  )
  const [current, previous] = years
  close(previous.months[10], 0.1)
  close(previous.months[11], 0.1)
  assert.equal(previous.months[0], null)
  close(previous.total, 0.21)
  close(current.months[0], -0.1)
  close(current.total, -0.1)
  close(current.cumulative, 1.21 * 0.9 - 1)
})

test("missing benchmark levels leave their months empty", () => {
  const [year] = monthlyReturns(
    ["2026-01-30", "2026-02-27", "2026-03-31"],
    [1, 1.01, null]
  )
  close(year.months[1], 0.01)
  assert.equal(year.months[2], null)
  assert.equal(year.total, null)
})

test("the CDI compares compounded; an index as the difference", () => {
  close(compareReturn(0.012, 0.01), 0.002)
  close(compareReturn(-0.02, 0.0001), -0.0201)
  // (1 + CDI) × (1 + x) = (1 + portfolio).
  close(compareReturn(0.012, 0.01, true), 1.012 / 1.01 - 1)
  close(compareReturn(1.689, 1.178, true), 2.689 / 2.178 - 1)
  assert.equal(compareReturn(0.1, -1, true), null)
  assert.equal(compareReturn(null, 0.01), null)
})

test("comparisons stop on the benchmark's last day", () => {
  const days = ["2025-12-30", "2026-01-30", "2026-02-02"]
  const rows = compareYears(days, [1, 1.02, 1.05], [1, 1.01, null], true)
  const year = rows.get(2026)
  close(year[0], 1.02 / 1.01 - 1) // January: 2% against 1%.
  assert.equal(year[1], null) // February has no CDI yet.
  close(year[12], 1.02 / 1.01 - 1) // The year runs to 30/01, not 02/02.
  close(year[13], 1.02 / 1.01 - 1)
})
