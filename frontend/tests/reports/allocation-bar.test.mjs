import assert from "node:assert/strict"
import test from "node:test"
import { allocationBar } from "../../lib/reports/allocation-bar.ts"

test("the bar keeps the parts with value, as shares of the total", () => {
  const bar = allocationBar(
    [
      {
        key: "equity",
        value: "300",
        classes: [
          // Out of order: the bar puts the largest first.
          { key: "fii", value: "30" },
          { key: "stocks", value: "270" },
          { key: "etf", value: "0" },
        ],
      },
      {
        key: "fixed_income",
        value: "700",
        classes: [{ key: "post", value: "700" }],
      },
      {
        key: "alternative",
        value: "0",
        classes: [{ key: "currency", value: "0" }],
      },
    ],
    "1000"
  )
  assert.deepEqual(
    bar.map((group) => [group.key, group.share, group.labeled]),
    [
      ["equity", 0.3, true],
      ["fixed_income", 0.7, true],
    ]
  )
  assert.deepEqual(bar[0].classes, [
    { key: "stocks", share: 0.27, ofGroup: 0.9, labeled: true },
    // Under 5% of the portfolio: no label, only the hint and the table.
    { key: "fii", share: 0.03, ofGroup: 0.1, labeled: false },
  ])
})

test("an empty portfolio draws no bar", () => {
  assert.deepEqual(allocationBar([], "0"), [])
})
