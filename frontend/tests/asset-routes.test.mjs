import assert from "node:assert/strict"
import { existsSync, readdirSync } from "node:fs"
import test from "node:test"
import {
  API_SEGMENTS,
  investmentPath,
  isDetailPath,
  isUnderDetailSegment,
} from "../lib/asset-routes.ts"

const appDir = new URL("../app/(app)/", import.meta.url)

test("every investment's page is /investments/[id], whatever its class", () => {
  // One details page: no class has its own folder any more.
  const pages = readdirSync(appDir).filter((name) =>
    existsSync(new URL(`${name}/[instrumentId]/page.tsx`, appDir))
  )
  assert.deepEqual(pages, ["investments"])
  for (const asset_class of Object.keys(API_SEGMENTS))
    assert.equal(
      investmentPath({ instrument_id: 7, asset_class }),
      "/investments/7"
    )
})

test("a link to an investment keeps the portfolio being viewed", () => {
  assert.equal(
    investmentPath({ instrument_id: 7 }, 2),
    "/investments/7?portfolio_id=2"
  )
  assert.equal(
    investmentPath({ instrument_id: 7 }, undefined),
    "/investments/7"
  )
})

test("each class has one API segment", () => {
  assert.deepEqual(API_SEGMENTS, {
    equity: "listed",
    fund: "funds",
    government_bond: "government-bonds",
    private_credit: "bank-securities",
    corporate_bond: "corporate-debt",
    securitized_credit: "corporate-debt",
  })
})

test("details pages are told apart from the lists under the same segment", () => {
  assert.ok(isDetailPath("/investments/12"))
  assert.ok(!isDetailPath("/investments/closed"))
  assert.ok(!isDetailPath("/investments"))
  assert.ok(!isDetailPath("/funds/12"))
  assert.ok(isUnderDetailSegment("/investments/abc"))
  assert.ok(!isUnderDetailSegment("/evolution"))
})
