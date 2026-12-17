import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import "../support/tsx-loader.mjs"

const { distinctNames, operationActions } =
  await import("../../lib/investments/action-names.ts")
const { HiddenValuesProvider } =
  await import("../../components/shell/hidden-values.tsx")
const { BankTimeline } =
  await import("../../components/bank-securities/timeline.tsx")
const { FundTimeline } = await import("../../components/funds/timeline.tsx")
const { BondTimeline } =
  await import("../../components/government-bonds/timeline.tsx")
const { CorporateTimeline } =
  await import("../../components/corporate-debt/timeline.tsx")

const accountName = (id) => ({ 1: "XP", 2: "Rico" })[id]
const menus = (html) =>
  [...html.matchAll(/aria-label="(Ações [^"]+)"/g)].map((match) =>
    match[1].replaceAll(" ", " ")
  )
const render = (timeline, data, hidden = false) =>
  renderToStaticMarkup(
    createElement(
      HiddenValuesProvider,
      { initialHidden: hidden },
      createElement(timeline, {
        data,
        accountName,
        onEdit() {},
        onDelete() {},
        onEditCoupon() {},
      })
    )
  )
const movement = (id, type, overrides = {}) => ({
  id,
  movement_type: type,
  movement_date: "2026-12-10",
  portfolio_id: 1,
  investment_account_id: 1,
  quantity: "2",
  unit_price: "1000",
  amount: "2000",
  net_amount: "2000",
  withholding_tax: "0",
  iof: "0",
  fees: "0",
  ...overrides,
})

test("an operation's actions say which one it is, and equal ones their place", () => {
  assert.equal(
    operationActions({
      what: "da compra de 100 PETR4",
      date: "10/12/2026",
      account: "XP",
    }),
    "Ações da compra de 100 PETR4 em 10/12/2026 na plataforma XP"
  )
  assert.deepEqual(
    [
      ...distinctNames([
        { key: 7, name: "a" },
        { key: 9, name: "b" },
        { key: 8, name: "a" },
      ]),
    ],
    [
      [7, "a (1 de 2)"],
      [9, "b"],
      [8, "a (2 de 2)"],
    ]
  )
})

test("every class tells apart the operations of the same day", () => {
  const cases = [
    [
      FundTimeline,
      (movements) => ({
        name: "Fundo Alfa",
        product: "fund",
        movements,
        history: {
          events: movements.map((item) => ({
            id: `trade:${item.id}`,
            trade_id: item.id,
            type: "buy",
            date: item.movement_date,
            quantity: item.quantity,
            amount: item.amount,
          })),
        },
      }),
      "subscription",
    ],
    [
      BondTimeline,
      (movements) => ({
        name: "Tesouro Selic 2031",
        movements,
        events: [],
        history: { events: [] },
      }),
      "purchase",
    ],
    [
      CorporateTimeline,
      (movements) => ({
        name: "Debênture Alfa",
        product: "DEB",
        movements,
        payments: [],
        history: { events: [] },
      }),
      "purchase",
    ],
    [
      BankTimeline,
      (movements) => ({ name: "CDB Alfa", movements, maturities: [] }),
      "application",
    ],
  ]
  for (const [timeline, data, type] of cases) {
    const html = render(
      timeline,
      data([
        movement(11, type),
        movement(12, type),
        movement(13, type, { investment_account_id: 2 }),
      ])
    )
    const names = menus(html)
    assert.equal(names.length, 3, timeline.name)
    assert.equal(new Set(names).size, 3, names.join("\n"))
    assert.ok(names.some((name) => name.endsWith("XP (1 de 2)")))
    assert.ok(names.some((name) => name.endsWith("plataforma Rico")))
    for (const id of [11, 12, 13])
      assert.match(html, new RegExp(`data-movement-id="${id}"`))
  }
})

test("hidden values stay out of the names and attributes", () => {
  const data = {
    name: "CDB Alfa",
    movements: [movement(1, "application", { amount: "1234.56" })],
    maturities: [],
  }
  assert.match(menus(render(BankTimeline, data))[0], /de R\$ 1\.234,56 em CDB/)
  const hidden = render(BankTimeline, data, true)
  assert.equal(
    menus(hidden)[0],
    "Ações da aplicação em CDB Alfa em 10/12/2026 na plataforma XP"
  )
  assert.doesNotMatch(hidden, /1\.?234/)
})
