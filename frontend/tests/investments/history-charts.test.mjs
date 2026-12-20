import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup as renderMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"
import "../support/tsx-loader.mjs"
import { history, accountName } from "../support/investment-fixtures.mjs"

const renderToStaticMarkup = (element) => plainMoney(renderMarkup(element))

const { InvestmentHistoryCharts, InvestmentChartTooltip } =
  await import("../../components/investments/history-charts.tsx")

test("historical chart loading and unavailable states do not draw fabricated price series", () => {
  const data = history()
  const render = () =>
    renderToStaticMarkup(
      createElement(InvestmentHistoryCharts, {
        history: data,
        accountName,
        currency: "BRL",
      })
    )
  assert.match(render(), /Aguardando a importação/)
  data.sync_status = "error"
  const html = render()
  assert.match(html, /Histórico de preços indisponível/)
  assert.match(html, /role="tablist"/)
  assert.doesNotMatch(html, /type="checkbox"/)
})

test("charts offer their data, built only when asked, in the series currency", () => {
  const data = history()
  data.points = [
    {
      date: "2025-01-02",
      price: "12",
      quantity: "100",
      cost: "1000",
      market_value: "1200",
      intraday: false,
    },
  ]
  const html = renderToStaticMarkup(
    createElement(InvestmentHistoryCharts, {
      history: data,
      accountName,
      currency: "USD",
    })
  )
  assert.doesNotMatch(html, /USD por unidade|Desde |Intradiário|Fechamento/)
  assert.match(html, /<summary[^>]*>Ver dados<span class="sr-only"> do preço/)
  assert.match(html, /Preço: 0,00% no período\./)
  // Closed, no table in the page: years of days would weigh on every load.
  assert.doesNotMatch(html, /<table/)
})

test("price tooltip keeps the close and real transaction prices distinct in a single tooltip", () => {
  const point = {
    date: "2026-04-22",
    price: 47.67,
    historical_close: "47.67",
    cost: 3000,
    market_value: 4767,
    intraday: false,
  }
  const events = [
    { id: "b", type: "buy", trade_id: 1, quantity: "100", unit_price: "30" },
    {
      id: "d",
      type: "dividend",
      status: "unconfirmed",
      amount_per_share: "0.6631",
      gross_amount: "66.31",
    },
    {
      id: "j",
      type: "jcp",
      status: "unconfirmed",
      amount_per_share: "0.1",
      net_amount: "8.5",
      gross_amount: "10",
    },
  ]
  const html = renderToStaticMarkup(
    createElement(InvestmentChartTooltip, { point, events, currency: "BRL" })
  )
  assert.equal((html.match(/role="tooltip"/g) ?? []).length, 1)
  for (const value of [
    "47,67",
    "30,00",
    "0,6631",
    "66,31",
    "8,50",
    "Total da posição",
  ])
    assert(html.includes(value), value)
  assert.doesNotMatch(
    html,
    /Recebido|Valor investido|Valor da posição|Fechamento/
  )
})

test("financial tooltip contains the matching day's historical price and remaining cost without events", () => {
  const point = {
    date: "2026-04-22",
    price: 47.67,
    historical_close: "95.34",
    cost: 3000,
    market_value: 4767,
    intraday: false,
  }
  const events = [
    { id: "d", type: "dividend", status: "received", net_amount: "66.31" },
  ]
  const html = renderToStaticMarkup(
    createElement(InvestmentChartTooltip, {
      point,
      events,
      currency: "USD",
      financial: true,
    })
  )
  assert.match(html, /22\/04\/2026/)
  assert.match(html, /95,34/)
  assert.match(html, /Valor investido/)
  assert.match(html, /Valor da posição/)
  assert.match(html, /US\$/)
  assert.doesNotMatch(html, /Dividendo|Recebido|66,31|47,67/)
})

test("chart tabs default to price and events with one visible chart panel and no synchronization", () => {
  const data = history()
  const html = renderToStaticMarkup(
    createElement(InvestmentHistoryCharts, {
      history: data,
      accountName,
      currency: "BRL",
    })
  )
  assert.match(html, /aria-selected="true"[^>]*>Preço e eventos/)
  assert.match(html, /aria-selected="false"[^>]*>Evolução financeira/)
  assert.equal((html.match(/role="tabpanel"/g) ?? []).length, 1)
})

test("ordinary price tooltip is a single compact date and price line", () => {
  const point = {
    date: "2026-08-03",
    price: 58.58,
    cost: 100,
    market_value: 200,
    intraday: false,
  }
  const html = renderToStaticMarkup(
    createElement(InvestmentChartTooltip, {
      point,
      events: [],
      currency: "BRL",
    })
  )
  assert.equal((html.match(/<p\b/g) ?? []).length, 1)
  assert.match(html, /03\/08\/2026 · R\$/)
  assert.match(html, /58,58/)
  assert.doesNotMatch(
    html,
    /Fechamento|Custo|Valor da posição|Intradiário|PETR4/
  )
  point.intraday = true
  assert.equal(
    renderToStaticMarkup(
      createElement(InvestmentChartTooltip, {
        point,
        events: [],
        currency: "BRL",
      })
    ),
    html
  )
})

test("distribution tooltip uses net cash instead of gross or market value, with class units", () => {
  const point = {
    date: "2026-08-03",
    price: 58.58,
    cost: 2000,
    market_value: 2929,
    intraday: false,
  }
  for (const [kind, unit] of [
    ["STOCK", "ação"],
    ["FII", "cota"],
    ["ETF", "cota"],
    ["BDR", "BDR"],
    [null, "unidade"],
  ]) {
    const event = {
      id: "d",
      type: "dividend",
      status: "received",
      amount_per_share: "0.8",
      calculated_gross_amount: "40",
      gross_amount: "41",
      withholding: "7",
      net_amount: "34",
    }
    const html = renderToStaticMarkup(
      createElement(InvestmentChartTooltip, {
        point,
        events: [event],
        currency: "USD",
        instrumentType: kind,
      })
    )
    assert(html.includes("por " + unit))
    assert.match(html, /Total líquido da posição: US\$/)
    assert.match(html, /34,00/)
    assert.doesNotMatch(html, /40,00|41,00|2.929,00|Recebido/)
  }
})

test("distributions paid with no position stay on the chart and out of the investment history", async () => {
  const { accountEvents } = await import("../../lib/investments/history.ts")
  const market = {
    id: "market:9",
    type: "dividend",
    action_id: 9,
    date: "2025-03-10",
    market_only: true,
    amount_per_share: "0.5",
    adjusted_amount_per_share: "0.5",
    yield: "0.02",
  }
  const sale = {
    id: "t",
    type: "sell",
    trade_id: 1,
    date: "2025-01-06",
    investment_account_id: 1,
    quantity: "10",
    unit_price: "30",
  }
  assert.deepEqual(
    accountEvents([market, sale]).map((event) => event.id),
    ["t"]
  )
  const point = {
    date: "2025-03-10",
    price: 25,
    cost: null,
    market_value: null,
    intraday: false,
  }
  const html = renderToStaticMarkup(
    createElement(InvestmentChartTooltip, {
      point,
      events: [market],
      currency: "BRL",
    })
  )
  assert.match(html, /R\$\s0,50 \(2,00%\)/)
  // No notice and no total: the amount per share and its yield say it all.
  assert.doesNotMatch(html, /Sem posição|Total/)
})

test("a distribution only shows the payment line when a date is available", () => {
  const point = { date: "2025-03-10", price: 25 }
  const event = {
    id: "d",
    type: "dividend",
    status: "received",
    ex_date: point.date,
    amount_per_share: "0.12345678",
    net_amount: "12.35",
  }
  const render = (events) =>
    renderToStaticMarkup(
      createElement(InvestmentChartTooltip, {
        point,
        events,
        currency: "BRL",
        instrumentType: "STOCK",
      })
    )
  assert.doesNotMatch(render([event]), /Data-ex/)
  const dated = {
    ...event,
    id: "j",
    type: "jcp",
    payment_date: "2025-04-15",
    withholding: "2",
    net_amount: "10.35",
  }
  assert.match(
    render([dated]),
    /Data-ex · (pagamento|a receber em) 15\/04\/2025/
  )
  const multiple = render([
    event,
    dated,
    { ...event, id: "other", amount_per_share: "0.00001234" },
  ])
  assert.doesNotMatch(multiple, /<table|Data-ex<|0,12345678/)
  assert.equal((multiple.match(/0,1235/g) ?? []).length, 2)
  assert.match(multiple, /0,00001234/)
  assert.match(multiple, /Total líquido da posição: R\$\s10,35/)
  assert.equal((multiple.match(/Total da posição:/g) ?? []).length, 2)
  assert.doesNotMatch(render([{ ...dated, ex_date: null }]), /Data-ex/)
})
