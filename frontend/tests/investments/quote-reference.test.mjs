import assert from "node:assert/strict"
import test from "node:test"
import { quoteReference } from "../../lib/investments/quote-reference.ts"

const now = new Date("2026-11-05T17:10:00Z")
const position = (overrides = {}) => ({
  market: "B3",
  current_price: "62.61",
  current_price_time: "2026-11-05T17:04:00Z",
  ...overrides,
})

test("today uses the quote's time in Brasilia, not the import or browser time", () => {
  assert.equal(quoteReference(position(), now).label, "Hoje, 14:04")
  assert.match(quoteReference(position(), now).detail, /intradiário.*Brasília/)
})

test("the detail says when the quote was last asked for", () => {
  assert.match(
    quoteReference(
      position({ current_price_updated_at: "2026-11-05T17:08:30Z" }),
      now
    ).detail,
    /Consultado hoje às 14:08\.$/
  )
  assert.match(
    quoteReference(
      position({ current_price_updated_at: "2026-11-04T21:35:00Z" }),
      now
    ).detail,
    /Consultado em 04\/11\/2026, 18:35\.$/
  )
  // Without the instant (or without its zone) nothing is guessed.
  assert.doesNotMatch(quoteReference(position(), now).detail, /Consultado/)
  assert.doesNotMatch(
    quoteReference(
      position({ current_price_updated_at: "2026-11-05T14:08:30" }),
      now
    ).detail,
    /Consultado/
  )
})

test("previous intraday dates and date boundaries do not imply a current quote", () => {
  assert.equal(
    quoteReference(
      position({ current_price_time: "2026-11-04T17:04:00-03:00" }),
      now
    ).label,
    "04/11/2026, 17:04"
  )
  assert.equal(
    quoteReference(
      position({ current_price_time: "2026-11-05T01:04:00Z" }),
      now
    ).label,
    "04/11/2026, 22:04"
  )
})

test("closing reference remains a trading date without timezone shifting", () => {
  assert.equal(
    quoteReference(
      position({ current_price: null, last_trading_date: "2026-11-04" }),
      now
    ).label,
    "Fechamento, 04/11/2026"
  )
})

test("missing dates and timezones never invent a timestamp", () => {
  assert.equal(
    quoteReference(position({ current_price_time: null }), now).label,
    "Data indisponível"
  )
  assert.equal(
    quoteReference(position({ current_price_time: "invalid" }), now).label,
    "Data indisponível"
  )
  assert.equal(
    quoteReference(
      position({ current_price: null, last_trading_date: null }),
      now
    ).label,
    "Data indisponível"
  )
  // The API always sends the zone; a time without one is not guessed.
  assert.equal(
    quoteReference(position({ current_price_time: "2026-11-05T14:04:00" }), now)
      .label,
    "Data indisponível"
  )
})

test("a debenture is on the curve of the purchase", () => {
  const debenture = position({
    asset_class: "corporate_bond",
    current_price: null,
    last_trading_date: "2026-11-24",
  })
  assert.equal(
    quoteReference(debenture, now).label,
    "Curva da compra, 24/11/2026"
  )
})
