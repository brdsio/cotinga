import assert from "node:assert/strict"
import test from "node:test"
import "../support/tsx-loader.mjs"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"

const { BankSummary } =
  await import("../../components/bank-securities/summary.tsx")

const text = (element) =>
  plainMoney(renderToStaticMarkup(element))
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")

const movement = (movement_type, overrides = {}) => ({
  id: 1,
  movement_type,
  movement_date: "2025-11-25",
  amount: "0",
  iof: "0",
  withholding_tax: "0",
  ...overrides,
})

// The case reported: one application, ten partial redemptions.
const details = (overrides = {}, summary = {}) => ({
  exempt: false,
  position: {},
  movements: [
    movement("application"),
    movement("redemption", { withholding_tax: "629.03" }),
  ],
  summary: {
    cost: "1720.18",
    value: "1963.92",
    value_date: "2026-11-25",
    unrealized: "243.74",
    realized: "2800.10",
    result: "3043.84",
    result_percentage: "0.14169",
    net_result_percentage: "0.135",
    tax: "36.56",
    iof: "0",
    net_value: "1927.36",
    purchases: "78645.04",
    proceeds: "79724.96",
    taxes_paid: "629.03",
    projected_maturity_value: null,
    ...summary,
  },
  ...overrides,
})

test("partial redemptions: total result, time-weighted %, and why it differs from bruto − investido", () => {
  const html = text(createElement(BankSummary, { data: details() }))
  assert.match(html, /Resultado \+R\$\s3\.043,84 \+14,2%[^·]*· antes do IR/)
  assert.doesNotMatch(html, /3,9%/)
  assert.match(
    html,
    /O resultado inclui \+R\$\s2\.800,10 realizados em resgates · R\$\s629,03 de IR e IOF retidos\./
  )
})

test("without redemptions there is no note", () => {
  const html = text(
    createElement(BankSummary, {
      data: details(
        { movements: [movement("application")] },
        {
          realized: "0",
          result: "243.74",
          taxes_paid: "0",
          proceeds: "0",
          purchases: "1720.18",
        }
      ),
    })
  )
  assert.match(html, /Resultado \+R\$\s243,74 \+14,2%[^·]*· antes do IR/)
  assert.doesNotMatch(html, /realizados em resgates/)
})

test("fully redeemed: the realized after IR, with the return after IR", () => {
  const html = text(
    createElement(BankSummary, {
      data: details(
        {
          position: null,
          movements: [
            movement("application"),
            movement("full_redemption", { withholding_tax: "629.03" }),
          ],
        },
        {
          cost: "0",
          value: "0",
          unrealized: "0",
          realized: "2800.10",
          result: "2800.10",
          proceeds: "79724.96",
        }
      ),
    })
  )
  assert.match(html, /Total resgatado R\$\s79\.724,96/)
  assert.match(
    html,
    /Resultado \+R\$\s2\.171,07 \+13,5%[^·]*· \+R\$\s2\.800,10 antes do IR/
  )
  assert.doesNotMatch(html, /realizados em resgates/)
})
