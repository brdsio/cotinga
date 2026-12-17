import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"
import "../support/tsx-loader.mjs"

const { AppRouterContext } =
  await import("next/dist/shared/lib/app-router-context.shared-runtime.js")
const { Dialog } = await import("../../components/ui/dialog.tsx")
const { InvestmentForm } =
  await import("../../components/listed/movement-form.tsx")
const { FundMovementForm } =
  await import("../../components/funds/movement-form.tsx")
const { BondMovementForm } =
  await import("../../components/government-bonds/movement-form.tsx")
const { BankMovementForm } =
  await import("../../components/bank-securities/movement-form.tsx")
const { CorporateMovementForm } =
  await import("../../components/corporate-debt/movement-form.tsx")

const initialOverview = {
  portfolios: [
    { id: 1, name: "Pessoal" },
    { id: 2, name: "Aposentadoria" },
  ],
  accounts: [
    { id: 1, institution: { name: "XP" }, default_currency: "BRL" },
    { id: 2, institution: { name: "Rico" }, default_currency: "BRL" },
  ],
}
const render = (form, props) =>
  renderToStaticMarkup(
    createElement(
      AppRouterContext.Provider,
      { value: { push() {}, replace() {}, refresh() {}, prefetch() {} } },
      createElement(
        Dialog,
        { open: true },
        createElement(form, { initialOverview, onCancel() {}, ...props })
      )
    )
  )
const tags = (html, pattern) => html.match(pattern) ?? []

test("every movement form names, labels and describes its fields", () => {
  const forms = [
    [InvestmentForm, {}, ["ticker", "trade_date", "quantity", "unit_price"]],
    [FundMovementForm, { product: "fund" }, ["movement_date", "quota"]],
    [FundMovementForm, { product: "pension" }, ["movement_date", "amount"]],
    [BondMovementForm, {}, ["movement_date", "unit_price", "quantity"]],
    [BankMovementForm, {}, ["movement_date", "rate", "maturity", "amount"]],
    [CorporateMovementForm, { kind: "debenture" }, ["unit_price", "quantity"]],
  ]
  for (const [form, props, names] of forms) {
    const html = render(form, props)
    for (const name of names)
      assert.match(html, new RegExp(`name="${name}"`), `${form.name}: ${name}`)
    const ids = new Set(
      tags(html, / id="[^"]+"/g).map((item) => item.slice(5, -1))
    )
    for (const tag of tags(html, /<input[^>]*>/g)) {
      // The hidden input of a combobox or select is not a field to type in.
      if (tag.includes('aria-hidden="true"')) continue
      assert.match(tag, / name="/, `${form.name}: ${tag}`)
      const id = tag.match(/ id="([^"]+)"/)[1]
      assert.ok(html.includes(`for="${id}"`), `${form.name}: ${id} has a label`)
    }
    for (const described of tags(html, /aria-describedby="[^"]+"/g))
      for (const id of described.slice(18, -1).split(" "))
        assert.ok(ids.has(id), `${form.name}: ${id} exists`)
    assert.doesNotMatch(html, /aria-invalid="true"/)
    // The platform missing is said on submitting, not by a dead button.
    assert.doesNotMatch(
      tags(html, /<button[^>]*type="submit"[^>]*>/g)[0],
      / disabled=/
    )
  }
})

test("every movement form asks for the date, the price, the size and then the rest", () => {
  const place = { portfolio_id: 1, investment_account_id: 1 }
  const taxes = ["withholding_tax", "iof"]
  const paid = { fees: "0", withholding_tax: "0", iof: "0", unit_price: "1" }
  const edit = (movement_type, values) => ({
    movement: {
      ...{ id: 7, version: 1, movement_date: "2026-01-05", quantity: "2" },
      ...{ amount: "2", quota: "1", redeem_all: false, movement_type },
      ...paid,
      ...place,
      ...values,
    },
  })
  const unit = ["unit_price", "quantity", "fees"]
  const cases = [
    [InvestmentForm, {}, ["ticker", "trade_date", ...unit]],
    [FundMovementForm, { product: "fund" }, ["quota", "amount"]],
    [FundMovementForm, { product: "pension" }, ["quota", "amount"]],
    [BondMovementForm, {}, unit],
    [BankMovementForm, {}, ["amount"]],
    [CorporateMovementForm, { kind: "debenture" }, unit],
    [CorporateMovementForm, { kind: "securitized" }, unit],
    [
      FundMovementForm,
      { product: "fund", ...edit("redemption") },
      ["quota", "amount", ...taxes],
    ],
    [BondMovementForm, edit("sale"), [...unit, ...taxes]],
    [BankMovementForm, edit("redemption"), ["amount", ...taxes]],
    [
      CorporateMovementForm,
      { kind: "debenture", ...edit("sale") },
      [...unit, ...taxes],
    ],
  ]
  for (const [form, props, names] of cases) {
    const html = render(form, props)
    const sale = !!props.movement
    const order = [
      ...(names.includes("trade_date") ? [] : ["movement_date"]),
      ...names,
      ...(sale ? [] : ["portfolio_id", "investment_account_id"]),
    ]
    const at = order.map((name) => html.indexOf(`name="${name}"`))
    const label = `${form.name} ${props.movement?.movement_type ?? "entry"}`
    assert.ok(!at.includes(-1), `${label}: ${order} at ${at}`)
    assert.deepEqual(
      at,
      [...at].sort((a, b) => a - b),
      `${label}: ${order}`
    )
  }
})

test("editing a Tesouro purchase keeps its costs", () => {
  const html = render(BondMovementForm, {
    initialBond: { code: "LTN-2030-01-01", name: "Tesouro Prefixado 2030" },
    movement: {
      id: 7,
      version: 1,
      portfolio_id: 1,
      investment_account_id: 1,
      movement_type: "purchase",
      movement_date: "2026-01-05",
      unit_price: "700",
      quantity: "2",
      fees: "3.50",
      withholding_tax: "0",
      iof: "0",
    },
  })
  const [costs] = tags(html, /<input[^>]*name="fees"[^>]*>/g)
  assert.match(costs, /value="3.50"/)
  assert.match(plainMoney(html), /1\.403,50/)
})
