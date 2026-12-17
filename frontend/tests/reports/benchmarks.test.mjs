import assert from "node:assert/strict"
import test from "node:test"
import { benchmarkChanges } from "../../lib/reports/benchmarks.ts"

const series = (points) => ({
  code: "cdi",
  name: "CDI",
  source: "",
  through: points.at(-1)?.[0] ?? null,
  points: points.map(([day, value]) => ({ day, value })),
})

test("benchmark changes are measured from the base day", () => {
  const cdi = series([
    ["2025-01-02", "1"],
    ["2025-01-03", "1.01"],
    ["2025-01-06", "1.0302"],
  ])
  const changes = benchmarkChanges(
    cdi,
    ["2025-01-03", "2025-01-06"],
    "2025-01-02"
  )
  assert.ok(Math.abs(changes[0] - 0.01) < 1e-12)
  assert.ok(Math.abs(changes[1] - 0.0302) < 1e-12)
})

test("a holiday carries the session before, and nothing comes before the first value", () => {
  const ibov = series([
    ["2025-01-03", "100"],
    ["2025-01-06", "110"],
  ])
  assert.deepEqual(
    benchmarkChanges(
      ibov,
      ["2025-01-02", "2025-01-03", "2025-01-04", "2025-01-06"],
      "2025-01-01"
    ),
    [null, 0, 0, 0.10000000000000009]
  )
  assert.deepEqual(benchmarkChanges(undefined, ["2025-01-03"], "2025-01-03"), [
    null,
  ])
})

test("nothing is carried past the last stored session", () => {
  const cdi = {
    ...series([
      ["2025-01-02", "1"],
      ["2025-01-03", "1.01"],
    ]),
    through: "2025-01-03",
  }
  assert.deepEqual(
    benchmarkChanges(cdi, ["2025-01-03", "2025-01-06"], "2025-01-02").map(
      (value) => (value == null ? null : Math.round(value * 1e6) / 1e6)
    ),
    [0.01, null]
  )
})

test("the menu groups every benchmark in order, CDI by default", async () => {
  const { BENCHMARKS, DEFAULT_BENCHMARKS, benchmarkGroups, listLabels } =
    await import("../../lib/reports/benchmarks.ts")
  const groups = benchmarkGroups()
  assert.deepEqual(
    groups.map((group) => group.name),
    ["Juros e inflação", "Bolsa", "Renda fixa", "Exterior"]
  )
  assert.deepEqual(
    groups.flatMap((group) => group.items.map((item) => item.code)),
    BENCHMARKS.map((item) => item.code)
  )
  assert.deepEqual(DEFAULT_BENCHMARKS, ["cdi"])
  assert.equal(listLabels(["CDI"]), "CDI")
  assert.equal(listLabels(["CDI", "IPCA", "IFIX"]), "CDI, IPCA e IFIX")
})

test("an asset's chart opens on CDI and its market's index", async () => {
  const { defaultBenchmarks } = await import("../../lib/reports/benchmarks.ts")
  assert.deepEqual(defaultBenchmarks(), ["cdi"])
  assert.deepEqual(defaultBenchmarks("STOCK"), ["cdi", "ibov"])
  assert.deepEqual(defaultBenchmarks("FUND", "Ações"), ["cdi", "ibov"])
  assert.deepEqual(defaultBenchmarks("PENSION_FUND", "Ações"), ["cdi", "ibov"])
  assert.deepEqual(defaultBenchmarks("FUND", "Renda Fixa"), ["cdi"])
  assert.deepEqual(defaultBenchmarks("FII"), ["cdi", "ifix"])
  assert.deepEqual(defaultBenchmarks("ETF"), ["cdi"])
})
