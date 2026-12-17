import assert from "node:assert/strict"
import test from "node:test"
import {
  mergeOpen,
  positionQuote,
  summarizePositions,
  sortPositions,
} from "../../lib/investments/position-summary.ts"

// Minimal position fixtures: only fields consumed by these calculations.
const position = (overrides = {}) => ({
  currency: "BRL",
  instrument_id: 1,
  ticker: "TEST3",
  quantity: "10",
  acquisition_cost: "100",
  last_close: "12",
  market_value: "120",
  current_price: null,
  current_market_value: null,
  ...overrides,
})

test("daily change sorts signed decimals in both directions with missing values last", () => {
  const rows = [
    position({ ticker: "MISSING", daily_change_percentage: null }),
    position({ ticker: "DOWN", daily_change_percentage: "-0.02" }),
    position({ ticker: "UP", daily_change_percentage: "0.1" }),
    position({ ticker: "FLAT", daily_change_percentage: "0" }),
  ]
  assert.deepEqual(
    sortPositions(rows, {
      field: "daily_change_percentage",
      direction: "ascending",
    }).map((p) => p.ticker),
    ["DOWN", "FLAT", "UP", "MISSING"]
  )
  assert.deepEqual(
    sortPositions(rows, {
      field: "daily_change_percentage",
      direction: "descending",
    }).map((p) => p.ticker),
    ["UP", "FLAT", "DOWN", "MISSING"]
  )
})

test("portfolio weight sorts by current value under a common denominator", () => {
  const rows = [
    position({ ticker: "SMALL", market_value: "50" }),
    position({
      ticker: "LARGE",
      current_price: "20",
      current_market_value: "200",
    }),
  ]
  assert.deepEqual(
    sortPositions(rows, {
      field: "portfolio_weight",
      direction: "ascending",
    }).map((p) => p.ticker),
    ["SMALL", "LARGE"]
  )
  assert.deepEqual(
    sortPositions(rows, {
      field: "portfolio_weight",
      direction: "descending",
    }).map((p) => p.ticker),
    ["LARGE", "SMALL"]
  )
})

test("excludes unquoted acquisition costs from result and percentage", () => {
  const summary = summarizePositions([
    position(),
    position({ acquisition_cost: "900", last_close: null, market_value: null }),
  ])
  assert.deepEqual(summary, {
    acquisitionCost: "100",
    totalAcquisitionCost: "1000",
    marketValue: "120",
    result: "20",
    percentage: 0.2,
    excluded: 1,
  })
})

test("uses the same intraday valuation as the table", () => {
  const current = position({
    current_price: "15.123456",
    current_market_value: "151.23456",
    current_price_time: "2026-11-05T14:00:00Z",
  })
  assert.equal(positionQuote(current).price, "15.123456")
  assert.equal(positionQuote(current).reference, "2026-11-05T14:00:00Z")
  assert.equal(summarizePositions([current]).marketValue, "151.23456")
  assert.equal(positionQuote(position()).current, false)
})

test("zero is a valid quote and a complete loss", () => {
  const summary = summarizePositions([
    position({ current_price: "0", current_market_value: "0" }),
  ])
  assert.equal(summary.marketValue, "0")
  assert.equal(summary.result, "-100")
  assert.equal(summary.percentage, -1)
  assert.equal(summary.excluded, 0)
})

test("unavailable prices never fabricate a zero market value or result", () => {
  const summary = summarizePositions([
    position({ last_close: null, market_value: null }),
  ])
  assert.equal(summary.acquisitionCost, null)
  assert.equal(summary.totalAcquisitionCost, "100")
  assert.equal(summary.marketValue, null)
  assert.equal(summary.result, null)
  assert.equal(summary.percentage, null)
  assert.equal(summary.excluded, 1)
})

test("no positions, zero denominator and missing market values", () => {
  assert.equal(summarizePositions([]).acquisitionCost, null)
  assert.equal(summarizePositions([]).result, null)
  const free = summarizePositions([position({ acquisition_cost: "0" })])
  assert.equal(free.result, "120")
  assert.equal(free.percentage, null)
  assert.equal(
    summarizePositions([position({ market_value: null })]).result,
    null
  )
})

test("does not label other currencies as BRL without exchange rates", () => {
  assert.equal(
    summarizePositions([position(), position({ currency: "USD" })]).marketValue,
    null
  )
})

test("aggregates multiple quoted costs as the percentage denominator", () => {
  const summary = summarizePositions([
    position(),
    position({ acquisition_cost: "300", market_value: "330" }),
  ])
  assert.equal(summary.acquisitionCost, "400")
  assert.equal(summary.marketValue, "450")
  assert.equal(summary.result, "50")
  assert.equal(summary.percentage, 0.125)
})

test("preserves decimal precision in totals and cancellation before display", () => {
  const summary = summarizePositions([
    position({ acquisition_cost: "0.15", market_value: "0.10" }),
    position({ acquisition_cost: "0.15", market_value: "0.20" }),
  ])
  assert.equal(summary.acquisitionCost, "0.30")
  assert.equal(summary.marketValue, "0.30")
  assert.equal(summary.result, "0.00")
  assert.equal(summary.percentage, 0)
  const large = summarizePositions([
    position({
      acquisition_cost: "9007199254740993.00000001",
      market_value: "9007199254740993.00000002",
    }),
  ])
  assert.equal(large.result, "0.00000001")
  assert.equal(large.acquisitionCost, "9007199254740993.00000001")
  assert.equal(
    summarizePositions([
      position({ acquisition_cost: "1e-8", market_value: "2e-8" }),
    ]).result,
    "0.00000001"
  )
})

test("sorts by ticker, quantity and acquisition cost without mutating positions", () => {
  const positions = [
    position({
      ticker: "ZZZZ3",
      quantity: "2",
      acquisition_cost: "9007199254740993",
    }),
    position({
      ticker: "AAAA3",
      quantity: "10",
      acquisition_cost: "9007199254740992",
    }),
  ]
  assert.deepEqual(
    sortPositions(positions, { field: "ticker", direction: "ascending" }).map(
      (p) => p.ticker
    ),
    ["AAAA3", "ZZZZ3"]
  )
  assert.deepEqual(
    sortPositions(positions, {
      field: "quantity",
      direction: "descending",
    }).map((p) => p.quantity),
    ["10", "2"]
  )
  assert.deepEqual(
    sortPositions(positions, {
      field: "acquisition_cost",
      direction: "ascending",
    }).map((p) => p.ticker),
    ["AAAA3", "ZZZZ3"]
  )
  assert.equal(positions[0].ticker, "ZZZZ3")
})

test("market sort uses intraday values, treats zero as available and puts missing values last", () => {
  const positions = [
    position({ ticker: "ZERO3", market_value: "0" }),
    position({ ticker: "NONE3", last_close: null, market_value: null }),
    position({
      ticker: "NOW3",
      current_price: "20",
      current_market_value: "200",
    }),
  ]
  assert.deepEqual(
    sortPositions(positions, {
      field: "market_value",
      direction: "ascending",
    }).map((p) => p.ticker),
    ["ZERO3", "NOW3", "NONE3"]
  )
  assert.deepEqual(
    sortPositions(positions, {
      field: "market_value",
      direction: "descending",
    }).map((p) => p.ticker),
    ["NOW3", "ZERO3", "NONE3"]
  )
})

test("descending market order breaks numeric ties by ticker ascending", () => {
  const positions = Object.freeze(
    [
      position({ ticker: "PETR4", market_value: "30" }),
      position({ ticker: "RBHG", last_close: null, market_value: null }),
      position({ ticker: "CYRE3", market_value: "4" }),
      position({ ticker: "RBHG11", market_value: "200" }),
      position({ ticker: "VALE3", market_value: "1000" }),
    ].map(Object.freeze)
  )
  const sort = { field: "market_value", direction: "descending" }
  assert.deepEqual(
    sortPositions(positions, sort).map((p) => p.ticker),
    ["VALE3", "RBHG11", "PETR4", "CYRE3", "RBHG"]
  )
  assert.equal(positions[0].ticker, "PETR4")
  for (const direction of ["ascending", "descending"]) {
    const tied = [
      position({ ticker: "ZZZZ3", market_value: "100.00" }),
      position({ ticker: "AAAA3", market_value: "1e2" }),
    ]
    assert.deepEqual(
      sortPositions(tied, { field: "market_value", direction }).map(
        (p) => p.ticker
      ),
      ["AAAA3", "ZZZZ3"]
    )
  }
})

test("unavailable positions remain last for every sortable column and direction", () => {
  const positions = [
    position({
      ticker: "AAAA3",
      quantity: "1",
      acquisition_cost: "0",
      last_close: null,
      market_value: null,
    }),
    position({ ticker: "ZZZZ3", market_value: "0" }),
  ]
  for (const field of [
    "ticker",
    "quantity",
    "acquisition_cost",
    "market_value",
  ]) {
    for (const direction of ["ascending", "descending"]) {
      assert.deepEqual(
        sortPositions(positions, { field, direction }).map((p) => p.ticker),
        ["ZZZZ3", "AAAA3"]
      )
    }
  }
})

test("refreshed quotes recalculate market order while manual sort criteria stay usable", () => {
  const positions = [
    position({ ticker: "AAAA3", quantity: "20", market_value: "100" }),
    position({ ticker: "ZZZZ3", quantity: "10", market_value: "200" }),
  ]
  const marketSort = { field: "market_value", direction: "descending" }
  assert.deepEqual(
    sortPositions(positions, marketSort).map((p) => p.ticker),
    ["ZZZZ3", "AAAA3"]
  )
  const refreshed = positions.map((p) =>
    p.ticker === "AAAA3"
      ? { ...p, current_price: "30", current_market_value: "600" }
      : p
  )
  assert.deepEqual(
    sortPositions(refreshed, marketSort).map((p) => p.ticker),
    ["AAAA3", "ZZZZ3"]
  )
  assert.deepEqual(
    sortPositions(refreshed, { field: "quantity", direction: "ascending" }).map(
      (p) => p.ticker
    ),
    ["ZZZZ3", "AAAA3"]
  )
  assert.equal(positions[0].current_market_value, null)
})

test("a group's daily change is that of the titles that have one", () => {
  const title = (market_value, daily_change, overrides = {}) =>
    position({
      market_value,
      daily_change,
      daily_change_percentage: daily_change && "0.1",
      daily_change_date: daily_change && "2025-01-09",
      daily_change_applies: true,
      net_purchases: "100",
      distributions_accounted: "0",
      economic_result: "1",
      ...overrides,
    })
  const bought = title("500", null, { daily_change_applies: false })
  const held = [title("101", "1"), title("302", "2")]

  // The title bought today comes first and stays out of both sums.
  const group = mergeOpen([bought, ...held], "CDB")
  assert.equal(Number(group.daily_change), 3)
  assert.equal(Number(group.daily_change_percentage), 3 / 400)
  assert.equal(group.daily_change_date, "2025-01-09")
  assert.equal(Number(group.market_value), 903)

  const onlyBought = mergeOpen([bought, bought], "CDB")
  assert.equal(onlyBought.daily_change_percentage, null)
  assert.equal(onlyBought.daily_change_applies, false)

  // A title without its price leaves the group's change unknown.
  const unpriced = mergeOpen([title(null, null), ...held], "CDB")
  assert.equal(unpriced.daily_change_percentage, null)
  assert.equal(unpriced.daily_change_applies, true)
})
