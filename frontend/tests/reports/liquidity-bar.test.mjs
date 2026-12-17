import assert from "node:assert/strict"
import test from "node:test"
import {
  PHONE_MARK_WIDTH,
  liquidityBar,
} from "../../lib/reports/liquidity-bar.ts"

const ORDER = ["d1", "d5", "m1", "m3", "y1", "y5"]
const MARKS = ["d1", "m1", "y1"]

test("segments run in time order with the cumulative share", () => {
  const { segments, marks } = liquidityBar(
    ORDER,
    [
      { key: "y5", value: "100" },
      { key: "d1", value: "200" },
      { key: "m1", value: "400" },
      { key: "m3", value: "0" },
      { key: "y1", value: "300" },
    ],
    "1000",
    MARKS
  )
  assert.deepEqual(
    segments.map((segment) => [segment.key, segment.cumulative]),
    [
      ["d1", 0.2],
      ["m1", 0.6],
      ["y1", 0.9],
      ["y5", 1],
    ]
  )
  assert.deepEqual(marks, [
    { key: "d1", at: 0, cumulative: 0.2, align: "end" },
    { key: "m1", at: 1, cumulative: 0.6, align: "end" },
    { key: "y1", at: 2, cumulative: 0.9, align: "end" },
  ])
})

test("a mark sits on the last segment it sums, and close marks give way", () => {
  const { marks } = liquidityBar(
    ORDER,
    [
      // Nothing in D+1: its mark is left out.
      { key: "d5", value: "50" },
      // Nothing between 30 days and 1 year: both marks would be on d5's end.
      { key: "y5", value: "950" },
    ],
    "1000",
    MARKS
  )
  assert.deepEqual(marks, [
    { key: "y1", at: 0, cumulative: 0.05, align: "start" },
  ])
})

test("a phone's narrower bar keeps fewer marks", () => {
  const buckets = [
    { key: "d1", value: "153" },
    { key: "d5", value: "291" },
    { key: "m1", value: "230" },
    { key: "m3", value: "77" },
    { key: "y1", value: "113" },
    { key: "y5", value: "136" },
  ]
  const keys = (width) =>
    liquidityBar(ORDER, buckets, "1000", MARKS, width).marks.map(
      (mark) => mark.key
    )
  assert.deepEqual(keys(PHONE_MARK_WIDTH), ["d1", "y1"])
  assert.deepEqual(keys(undefined), ["d1", "m1", "y1"])
})

test("an empty portfolio draws no bar", () => {
  assert.deepEqual(liquidityBar(ORDER, [], "0", MARKS), {
    segments: [],
    marks: [],
  })
})
