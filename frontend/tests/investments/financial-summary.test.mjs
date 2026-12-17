import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup as renderMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"
import "../support/tsx-loader.mjs"
import { history, summary } from "../support/investment-fixtures.mjs"

const renderToStaticMarkup = (element) => plainMoney(renderMarkup(element))

const { InvestmentFinancialSummary } =
  await import("../../components/investments/financial-summary.tsx")
const { investmentChange } = await import("../../lib/investments/format.ts")

test("details summary has exactly four principal metrics and never invents an unavailable valuation", () => {
  const html = summary(history())
  const primary = html.match(/<dl[^>]*>([\s\S]*?)<\/dl>/)[1]
  assert.equal((primary.match(/<dt\b/g) ?? []).length, 4)
  assert.deepEqual(
    [...primary.matchAll(/<dt[^>]*>(.*?)<\/dt>/g)].map((match) => match[1]),
    ["Valor atual", "Valor investido", "Resultado", "Proventos"]
  )
  assert.match(primary, /Indisponível/)
  assert.equal((html.match(/<dl\b/g) ?? []).length, 1)
  assert.doesNotMatch(
    html,
    /confirmados|a receber|a confirmar|Quantidade atual|Preço médio|Resultado dos fluxos registrados/
  )
  assert.match(html, /sm:grid-cols-2 lg:grid-cols-4/)
})

test("closed investment preserves receipts and calculates gain over historical purchases", () => {
  const data = history()
  Object.assign(data.summary, {
    quantity: "0",
    cost: "0",
    market_value: "0",
    distributions_received: "85",
    realized: "200",
    unrealized: "0",
    economic_result: "285",
    has_sales: true,
  })
  const html = summary(data)
  assert.match(html, /85,00/)
  // The percentage shows 1 digit; the full value is for hover and screen readers.
  assert.match(html, /\+R\$\s285,00/)
  assert.match(html, /\+28,5%.*\+28,50%/)
  assert.match(html, /não possui posição atual/)
})

test("summary omits future and unresolved amounts from its main presentation", () => {
  const data = history()
  Object.assign(data.summary, {
    distributions_received: "8.5",
    distributions_unconfirmed: "10",
    distributions_receivable: "20",
  })
  const html = summary(data)
  assert.match(html, /8,50/)
  assert.doesNotMatch(html, /a confirmar|a receber/)
})

test("summary presents only the accounted total without obsolete state breakdown", () => {
  const data = history()
  Object.assign(data.summary, {
    distributions_received: "8.5",
    distributions_accounted: "18.5",
    distributions_receivable: "30",
  })
  const html = summary(data)
  assert.match(html, /18,50/)
  assert.match(html, />Proventos<\/dt>/)
  assert.doesNotMatch(html, /confirmados|a receber/)
})

test("gain uses signed monetary and percentage results without trade triangles", () => {
  assert.match(
    investmentChange("399", "0.1596", "BRL"),
    /^\+R\$.*399,00 \(\+15,96%\)$/
  )
  assert.match(
    investmentChange("-180", "-0.072", "BRL"),
    /^−R\$.*180,00 \(−7,20%\)$/
  )
  assert.match(investmentChange("0", "0", "BRL"), /^R\$.*0,00 \(0,00%\)$/)
  assert.doesNotMatch(investmentChange("1", null, "BRL"), /%/)
  assert.equal(investmentChange(null, null, "BRL"), "Indisponível")
  const data = history()
  Object.assign(data.summary, {
    cost: "2500",
    net_purchases: "2500",
    market_value: "2899",
    economic_result: "399",
    unrealized: "399",
    unrealized_percentage: "0.1596",
  })
  const html = summary(data)
  const metric = html.match(/Resultado<\/dt>([\s\S]*?)<\/div>/)[1]
  assert.match(metric, /399,00/)
  assert.match(metric, /15,96%/)
  assert.doesNotMatch(metric, /svg|▲|▼/)
})

test("current price, average cost and quote date appear in the requested metrics", () => {
  const data = history()
  Object.assign(data.summary, {
    quantity: "200",
    cost: "7595",
    average_price: "37.975",
    market_value: "9112",
    net_purchases: "7595",
    economic_result: "1883.43",
  })
  const position = {
    current_price: "45.56",
    current_price_time: "2025-01-10T14:30:00-03:00",
    last_close: "44",
    market: "B3",
    sync: { status: "ready" },
  }
  const render = () =>
    renderToStaticMarkup(
      createElement(InvestmentFinancialSummary, {
        data: {
          currency: "BRL",
          instrument_type: "STOCK",
          position,
          history: data,
        },
      })
    )
  const html = render()
  const current = html.match(/Valor atual<\/dt>([\s\S]*?)<\/div>/)[1]
  const cost = html.match(/Valor investido<\/dt>([\s\S]*?)<\/div>/)[1]
  assert.match(current, /9\.112,00/)
  assert.match(current, /200 ações a R\$.*45,56/)
  assert.match(cost, /7\.595,00/)
  assert.match(cost, /200 ações · PM R\$.*37,98<\/dd>/)
  assert.doesNotMatch(cost, /14:30|Hoje/)
  assert.doesNotMatch(
    html,
    /Parcial|Proventos automáticos|Proventos contabilizados/
  )
  data.summary.economic_result = "-100"
  assert.match(render(), />Resultado<\/dt>/)
  position.current_price = null
  assert.match(render(), /200 ações a R\$.*44,00/)
})

test("summary combines quantity and average cost using the instrument vocabulary", () => {
  for (const [kind, unit] of [
    ["STOCK", "ações"],
    ["FII", "cotas"],
    ["ETF", "cotas"],
    ["BDR", "BDRs"],
    [null, "unidades"],
  ]) {
    const data = history()
    const html = renderToStaticMarkup(
      createElement(InvestmentFinancialSummary, {
        data: {
          currency: "BRL",
          instrument_type: kind,
          position: null,
          history: data,
        },
      })
    )
    assert.match(html, new RegExp(`100 ${unit} · PM R\\$`))
    assert.equal((html.match(/10,00/g) ?? []).length, 1)
  }
})

test("ETF invested detail uses quotas and does not depend on a ticker-specific rule", () => {
  const data = history()
  Object.assign(data.summary, {
    quantity: "100",
    cost: "12000",
    average_price: "120",
  })
  for (const ticker of ["IVVB11", "OUTRO11"]) {
    const html = renderToStaticMarkup(
      createElement(InvestmentFinancialSummary, {
        data: {
          ticker,
          currency: "BRL",
          instrument_type: "ETF",
          position: null,
          history: data,
        },
      })
    )
    assert.match(html, /100 cotas · PM R\$.*120,00/)
    assert.doesNotMatch(html, /100 unidades/)
  }
})
