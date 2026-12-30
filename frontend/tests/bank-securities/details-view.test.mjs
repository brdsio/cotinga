import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { history } from "../support/investment-fixtures.mjs"

const { AppRouterContext } =
  await import("next/dist/shared/lib/app-router-context.shared-runtime.js")
const { BankSecurityDetailsView } =
  await import("../../components/bank-securities/details-view.tsx")

test("a matured CDB still allows recording earlier redemptions", () => {
  const initial = {
    instrument_id: 1,
    name: "CDB Teste",
    product: "CDB",
    issuer: { name: "Banco Teste" },
    maturity: "2025-01-10",
    matured_on: "2025-01-10",
    position: null,
    lots: [],
    movements: [
      {
        id: 1,
        movement_type: "application",
        movement_date: "2025-01-02",
        amount: "1000",
        portfolio_id: 1,
        investment_account_id: 1,
      },
    ],
    maturities: [
      {
        date: "2025-01-10",
        portfolio_id: 1,
        investment_account_id: 1,
        gross: "1001",
        net: "1001",
        tax: "0",
        iof: "0",
      },
    ],
    summary: {
      tax: "0",
      iof: "0",
      purchases: "1000",
      proceeds: "1001",
      taxes_paid: "0",
      result: "1",
    },
    history: history(),
    limitations: [],
  }
  const html = renderToStaticMarkup(
    createElement(
      AppRouterContext.Provider,
      { value: {} },
      createElement(BankSecurityDetailsView, {
        initial,
        sort: { field: "ticker", direction: "ascending" },
        closedSort: { field: "closed_on", direction: "descending" },
        overview: { portfolios: [], accounts: [] },
      })
    )
  )
  assert.match(html, /venceu em 10\/01\/2025/)
  const button = html
    .match(/<button[^>]*>[\s\S]*?<\/button>/g)
    ?.find((item) => item.includes("Registrar operação"))
  assert.ok(button)
  assert.doesNotMatch(button, /\sdisabled=|aria-disabled="true"/)
})
