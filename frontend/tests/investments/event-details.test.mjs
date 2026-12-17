import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup as renderMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"
import "../support/tsx-loader.mjs"
import { accountName } from "../support/investment-fixtures.mjs"

const renderToStaticMarkup = (element) => plainMoney(renderMarkup(element))

const { InvestmentEventDetails } =
  await import("../../components/investments/event-details.tsx")
const { InvestmentTimeline } =
  await import("../../components/investments/timeline.tsx")

test("unknown eligibility and tax remain explicitly unconfirmed in event details", () => {
  const html = renderToStaticMarkup(
    createElement(InvestmentEventDetails, {
      accountName,
      event: {
        id: "event:1",
        type: "cash_distribution",
        date: null,
        source: "yahoo",
        status: "unconfirmed",
        eligible_quantity: null,
        amount_per_share: "0.74813",
        eligibility_date: null,
        ex_date: null,
        gross_amount: null,
        net_amount: null,
        withholding: null,
      },
    })
  )
  assert.match(html, /0,74813/)
  assert.match(html, /Quantidade não confirmada a R\$/)
  assert.match(html, /IR retido<\/dt><dd[^>]*>Não confirmado/)
  assert.match(html, /Pagamento<\/dt><dd[^>]*>Não informada/)
})

test("a dividend without withholding is one line and estimated JCP tax is visible", () => {
  const event = {
    id: "event:1",
    date: "2026-03-09",
    status: "received",
    amount_per_share: "1",
    gross_amount: "100",
    net_amount: "100",
    withholding: null,
  }
  const render = (changes) =>
    renderToStaticMarkup(
      createElement(InvestmentEventDetails, {
        accountName,
        event: { ...event, ...changes },
      })
    )
  const dividend = render({ type: "dividend", eligible_quantity: "100" })
  assert.match(dividend, /100 unidades a R\$\s1,00/)
  assert.doesNotMatch(dividend, /IR retido|Valor líquido/)
  const jcp = render({
    type: "jcp",
    withholding: "17.5",
    net_amount: "82.5",
    tax_treatment: "estimated",
  })
  // The tax and the net amount stay above "Mais detalhes".
  assert.match(jcp, /IR retido \(estimativa\).*Valor líquido.*<details/)
})

test("records read in today's units and keep their own units as secondary evidence", () => {
  const events = [
    {
      id: "t",
      type: "buy",
      trade_id: 1,
      date: "2017-11-07",
      investment_account_id: 1,
      quantity: "4",
      unit_price: "2298.99",
      unit_factor: "100",
      adjusted_quantity: "400",
      adjusted_unit_price: "22.9899",
      adjustment_action_ids: [7],
    },
    {
      id: "d",
      type: "income",
      action_id: 9,
      date: "2017-12-01",
      investment_account_id: 1,
      status: "received",
      eligible_quantity: "4",
      amount_per_share: "10.2939",
      unit_factor: "100",
      adjusted_quantity: "400",
      adjusted_amount_per_share: "0.102939",
      net_amount: "41.1756",
    },
    {
      id: "u",
      type: "buy",
      trade_id: 2,
      date: "2026-01-05",
      investment_account_id: 1,
      quantity: "10",
      unit_price: "17",
      unit_factor: "1",
      adjusted_quantity: "10",
      adjusted_unit_price: "17",
    },
  ]
  const trades = [
    {
      id: 1,
      operation_type: "buy",
      quantity: "4",
      unit_price: "2298.99",
      total_disbursement: "9267.52",
    },
    {
      id: 2,
      operation_type: "buy",
      quantity: "10",
      unit_price: "17",
      total_disbursement: "170",
    },
  ]
  const html = renderToStaticMarkup(
    createElement(InvestmentTimeline, {
      events,
      trades,
      currency: "BRL",
      accountName,
      onSelect() {},
      onEdit() {},
      onDelete() {},
      registerAction() {},
      instrumentType: "FII",
    })
  )
  assert.match(html, /Compra de 400 cotas a R\$\s22,99/)
  assert.match(html, /Na operação: 4 cotas a R\$\s2\.298,99/)
  assert.match(html, /de R\$\s0,102939 por cota · 400 cotas/)
  // Only the trade: unchanged units need no note, and a distribution's are
  // in its details.
  assert.equal((html.match(/Na operação/g) ?? []).length, 1)

  const split = {
    id: "s",
    type: "split",
    action_id: 7,
    date: "2018-04-27",
    ratio_numerator: "10",
    ratio_denominator: "1",
  }
  const details = renderToStaticMarkup(
    createElement(InvestmentEventDetails, {
      accountName,
      event: events[0],
      adjustments: [split],
      instrumentType: "FII",
    })
  )
  assert.match(details, /400 cotas a R\$\s22,99/)
  assert.match(details, /Na operação<\/dt><dd[^>]*>4 cotas a R\$\s2\.298,99/)
  assert.match(
    details,
    /Ajustada por<\/dt><dd[^>]*><span>Desdobramento de 1 para 10<\/span><span[^>]*>27\/04\/2018/
  )
})
