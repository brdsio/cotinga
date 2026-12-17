import assert from "node:assert/strict"
import test from "node:test"
import {
  closedPositionsHref,
  positiveId,
  walletSort,
  walletQuery,
} from "../../lib/investments/context.ts"

test("investment context only accepts positive integer identifiers", () => {
  assert.equal(positiveId("42"), 42)
  for (const value of [undefined, "0", "-1", "1.5", "abc", "9007199254740992"])
    assert.equal(positiveId(value), undefined)
})

test("wallet context preserves portfolio and manual sorting in a return URL", () => {
  const sort = walletSort("economic_result", "ascending")
  assert.deepEqual(sort, { field: "economic_result", direction: "ascending" })
  const query = new URLSearchParams(walletQuery(12, sort))
  assert.equal(query.get("portfolio_id"), "12")
  assert.equal(query.get("sort"), "economic_result")
  assert.equal(query.get("direction"), "ascending")
  assert.equal(
    new URLSearchParams(walletQuery(undefined, sort)).has("portfolio_id"),
    false
  )
})

test("unknown sorting parameters fall back to descending market value", () => {
  assert.deepEqual(walletSort("bad", "bad"), {
    field: "market_value",
    direction: "descending",
  })
})

test("daily variation and allocation sorting survive return URLs", () => {
  for (const field of ["daily_change_percentage", "portfolio_weight"]) {
    for (const direction of ["ascending", "descending"]) {
      const query = new URLSearchParams(walletQuery(12, { field, direction }))
      assert.deepEqual(walletSort(query.get("sort"), query.get("direction")), {
        field,
        direction,
      })
    }
  }
})

test("closed positions link keeps the portfolio being viewed", () => {
  assert.equal(closedPositionsHref(12), "/investments/closed?portfolio_id=12")
  assert.equal(closedPositionsHref(undefined), "/investments/closed")
})
