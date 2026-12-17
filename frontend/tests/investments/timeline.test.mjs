import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup as renderMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"
import "../support/tsx-loader.mjs"
import {
  history,
  accountName,
  summary,
} from "../support/investment-fixtures.mjs"

const renderToStaticMarkup = (element) => plainMoney(renderMarkup(element))

const { InvestmentHistoryCharts, InvestmentChartTooltip } =
  await import("../../components/investments/history-charts.tsx")
const { InvestmentFinancialSummary } =
  await import("../../components/investments/financial-summary.tsx")
const { InvestmentEventSymbol, InvestmentPriceMarker } =
  await import("../../components/investments/event-marker.tsx")
const { InvestmentTimeline, closedCycleStarts, filterInvestmentEvents } =
  await import("../../components/investments/timeline.tsx")
const { instrumentUnit } = await import("../../lib/investments/terminology.ts")

test("monochrome events distinguish purchases, sales and grouped distributions", () => {
  for (const type of ["buy", "sell", "distribution"]) {
    const html = renderToStaticMarkup(
      createElement(
        "svg",
        null,
        createElement(InvestmentEventSymbol, { type, count: 3 })
      )
    )
    assert.match(html, new RegExp(`data-event-symbol="${type}"`))
    assert.match(html, />3<\/text>/)
    if (type === "distribution") assert.match(html, />\$<\/text>/)
    assert.doesNotMatch(html, /green|red|emoji/)
  }
})

test("timeline remains compact and keeps all same-date events in contextual actions", () => {
  const events = [
    {
      id: "buy:1",
      trade_id: 1,
      type: "buy",
      date: "2025-01-02",
      quantity: "100",
      unit_price: "30",
      amount: "3000",
    },
    {
      id: "div:1",
      type: "jcp",
      status: "unconfirmed",
      date: "2025-01-02",
      gross_amount: "134.81",
    },
    {
      id: "div:2",
      type: "dividend",
      status: "received",
      date: "2025-01-02",
      net_amount: "50",
    },
  ]
  const html = renderToStaticMarkup(
    createElement(InvestmentTimeline, {
      events,
      trades: [],
      currency: "BRL",
      accountName,
      onSelect() {},
      onEdit() {},
      onDelete() {},
      registerAction() {},
    })
  )
  assert.equal((html.match(/<li\b/g) ?? []).length, 3)
  assert.equal((html.match(/aria-haspopup="menu"/g) ?? []).length, 3)
  assert.doesNotMatch(html, /aria-haspopup="dialog"/)
  assert.doesNotMatch(
    html,
    /Confirmar recebimento|Consultar evento|Preço unitário/
  )
  assert.deepEqual(
    filterInvestmentEvents(events, "trades").map((e) => e.id),
    ["buy:1"]
  )
  assert.deepEqual(
    filterInvestmentEvents(events, "distributions").map((e) => e.id),
    ["div:1", "div:2"]
  )
})

test("price markers remain keyboard buttons with an accessible event name", () => {
  const html = renderToStaticMarkup(
    createElement(
      "svg",
      null,
      createElement(InvestmentPriceMarker, {
        type: "buy",
        count: 2,
        cx: 100,
        cy: 50,
        role: "button",
        tabIndex: 0,
        "aria-label": "Duas compras em 10/10/2025",
        "aria-haspopup": "dialog",
      })
    )
  )
  assert.match(html, /role="button"/)
  assert.match(html, /transform="translate\(100,50\)"/)
  assert.doesNotMatch(html, /<line\b/)
  assert.match(html, /tabindex="0"/)
  assert.match(html, /aria-label="Duas compras em 10\/10\/2025"/)
  assert.match(html, /aria-haspopup="dialog"/)
})

test("long mixed histories expose simple filter tabs", () => {
  const events = Array.from({ length: 8 }, (_, index) => ({
    id: `e:${index}`,
    type: index % 2 ? "jcp" : "buy",
    trade_id: index % 2 ? undefined : index + 1,
    status: index % 2 ? "unconfirmed" : undefined,
    date: "2025-01-02",
  }))
  const html = renderToStaticMarkup(
    createElement(InvestmentTimeline, {
      events,
      trades: [],
      currency: "BRL",
      accountName,
      onSelect() {},
      onEdit() {},
      onDelete() {},
      registerAction() {},
    })
  )
  assert.match(html, /role="tablist"/)
  assert.match(html, /Filtrar histórico/)
  assert.match(html, />Todos</)
  assert.match(html, />Operações</)
  assert.match(html, />Proventos</)
})

test("history shows net dividends and the user's note without a net caption", () => {
  for (const net of ["34", "0"]) {
    const event = {
      id: "d",
      type: "dividend",
      status: "received",
      date: "2025-01-02",
      gross_amount: "40",
      withholding: net === "0" ? "40" : "6",
      net_amount: net,
      note: "Imposto conforme extrato",
    }
    const html = renderToStaticMarkup(
      createElement(InvestmentTimeline, {
        events: [event],
        trades: [],
        currency: "BRL",
        accountName,
        onSelect() {},
        onEdit() {},
        onRepeat() {},
        onDelete() {},
        registerAction() {},
      })
    )
    assert.match(html, /Imposto conforme extrato/)
    assert.match(html, net === "0" ? /0,00/ : /34,00/)
    assert.doesNotMatch(html, /40,00|Bruto atribuído|Líquido/)
  }
})

test("history only adds a receipt note when tax and a nonblank note were supplied", () => {
  for (const [withholding, note, visible] of [
    ["0", "Conferido", true],
    [null, "Conferido", false],
    ["5", "   ", false],
  ]) {
    const event = {
      id: "d",
      type: "dividend",
      status: "received",
      date: "2025-01-02",
      net_amount: "35",
      withholding,
      note,
    }
    const html = renderToStaticMarkup(
      createElement(InvestmentTimeline, {
        events: [event],
        trades: [],
        currency: "BRL",
        accountName,
        onSelect() {},
        onEdit() {},
        onRepeat() {},
        onDelete() {},
        registerAction() {},
      })
    )
    assert.equal(html.includes("Conferido"), visible)
    assert.doesNotMatch(html, /Líquido/)
  }
})

test("history uses the confirmed instrument's vocabulary without guessing distribution tax nature", () => {
  for (const kind of ["STOCK", "FII", "ETF", "BDR", null]) {
    const events = [{ id: "t", type: "buy", trade_id: 1, date: "2025-01-02" }]
    const trades = [
      {
        id: 1,
        operation_type: "buy",
        quantity: "100",
        unit_price: "30",
        total_disbursement: "3000",
        ticker: "TEST",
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
        instrumentType: kind,
      })
    )
    assert(html.includes("Compra de 100 " + instrumentUnit(kind, true)))
  }
})

test("closed sales are explicit in history, both tooltips and accessible chart data", () => {
  const event = {
    id: "trade:2",
    trade_id: 2,
    type: "sell",
    date: "2025-01-10",
    position_closed: true,
    quantity: "10",
    unit_price: "12",
  }
  const point = {
    date: event.date,
    price: 12,
    historical_close: "12",
    cost: 0,
    market_value: 0,
    quantity: "0",
    intraday: false,
  }
  const html = renderToStaticMarkup(
    createElement(InvestmentTimeline, {
      events: [event],
      trades: [],
      currency: "BRL",
      accountName,
      onSelect() {},
      onEdit() {},
      onRepeat() {},
      onDelete() {},
      registerAction() {},
    })
  )
  assert.match(html, /Posição zerada/)
  for (const financial of [false, true]) {
    assert.match(
      renderToStaticMarkup(
        createElement(InvestmentChartTooltip, {
          point,
          events: [event],
          currency: "BRL",
          financial,
          closed: true,
        })
      ),
      /Posição zerada/
    )
  }
  const data = { ...history(), points: [point], events: [event] }
  assert.match(
    renderToStaticMarkup(
      createElement(InvestmentHistoryCharts, { history: data, currency: "BRL" })
    ),
    /Posição zerada/
  )
})

test("closed investment summarizes purchases, sales and the closing date of the last cycle", () => {
  const data = history()
  Object.assign(data.summary, {
    quantity: "0",
    cost: "0",
    market_value: "0",
    net_purchases: "1000",
    net_sales: "1200",
    economic_result: "200",
    has_sales: true,
  })
  data.events = [
    {
      id: "s2",
      type: "sell",
      trade_id: 4,
      quantity: "50",
      date: "2025-03-11",
      position_closed: true,
    },
    { id: "b2", type: "buy", trade_id: 3, quantity: "50", date: "2025-03-01" },
    {
      id: "s1",
      type: "sell",
      trade_id: 2,
      quantity: "50",
      date: "2025-02-01",
      position_closed: true,
    },
    { id: "b1", type: "buy", trade_id: 1, quantity: "50", date: "2025-01-02" },
  ]
  const html = summary(data)
  assert.deepEqual(
    [...html.matchAll(/<dt[^>]*>(.*?)<\/dt>/g)].map((match) => match[1]),
    ["Total vendido", "Valor investido", "Resultado", "Proventos"]
  )
  assert.match(html, /100 unidades · PM .*R\$\s10,00/)
  assert.match(html, /100 unidades · PM .*R\$\s12,00/)
  // When and after how long it closed is in the history, not the summary.
  assert.doesNotMatch(html, /Posição encerrada|não possui posição/)
  const timeline = renderToStaticMarkup(
    createElement(InvestmentTimeline, {
      events: data.events,
      trades: [],
      currency: "BRL",
      accountName,
      onSelect() {},
      onEdit() {},
      onRepeat() {},
      onDelete() {},
      registerAction() {},
    })
  )
  // Each cycle counts from its own first trade.
  assert.match(timeline, /11\/03\/2025 · .* · Posição zerada após 10 dias/)
  assert.match(timeline, /01\/02\/2025 · .* · Posição zerada após 30 dias/)
})

test("distributions show their yield and the block shows its share of the amount invested", () => {
  const event = {
    id: "d",
    type: "income",
    action_id: 9,
    date: "2025-01-10",
    investment_account_id: 1,
    status: "received",
    eligible_quantity: "100",
    amount_per_share: "0.085",
    net_amount: "8.5",
    yield: "0.0085",
  }
  const timeline = renderToStaticMarkup(
    createElement(InvestmentTimeline, {
      events: [event],
      trades: [],
      currency: "BRL",
      accountName,
      onSelect() {},
      onEdit() {},
      onDelete() {},
      registerAction() {},
      instrumentType: "FII",
    })
  )
  assert.match(timeline, /100 cotas · yield de 0,85%/)
  const point = {
    date: "2025-01-10",
    price: 10,
    cost: null,
    market_value: null,
    intraday: false,
  }
  assert.match(
    renderToStaticMarkup(
      createElement(InvestmentChartTooltip, {
        point,
        events: [event],
        currency: "BRL",
        instrumentType: "FII",
      })
    ),
    /R\$\s0,085 \(0,85%\)/
  )
  // No close on the data-com: no yield, never a guessed one.
  assert.doesNotMatch(
    renderToStaticMarkup(
      createElement(InvestmentChartTooltip, {
        point,
        events: [{ ...event, yield: null }],
        currency: "BRL",
      })
    ),
    /%/
  )

  const base = history()
  const html = summary({
    ...base,
    summary: {
      ...base.summary,
      distributions_accounted: "44",
      distributions_received: "44",
    },
  })
  assert.match(html, /4,4%.*do valor investido<\/dd>/)
  assert.doesNotMatch(summary(base), /do valor investido/)
})

test("a day trade is named as such and marks no closing on the chart", () => {
  const trade = (id, type) => ({
    id: `trade:${id}`,
    trade_id: id,
    type,
    date: "2017-06-06",
    day_trade: true,
    position_closed: type === "sell",
    quantity: "10",
    unit_price: type === "buy" ? "61.09" : "61.11",
  })
  const point = {
    date: "2017-06-06",
    price: 61,
    historical_close: "61",
    cost: 0,
    market_value: 0,
    quantity: "0",
    intraday: false,
  }
  const data = history()
  Object.assign(data, {
    points: [point],
    events: [trade(2, "sell"), trade(1, "buy")],
  })
  Object.assign(data.summary, {
    quantity: "0",
    cost: "0",
    market_value: "0",
    net_purchases: "620.12",
    net_sales: "601.86",
    economic_result: "-18.26",
    distributions_accounted: "0",
  })
  const summary = renderToStaticMarkup(
    createElement(InvestmentFinancialSummary, {
      data: {
        ticker: "BOVA11",
        currency: "BRL",
        instrument_type: "ETF",
        position: null,
        history: data,
      },
    })
  )
  assert.match(
    summary,
    /Proventos<\/dt><dd[^>]*><span aria-hidden="true">—<\/span><span class="sr-only">Sem proventos/
  )
  assert.doesNotMatch(summary, /após 0 dias/)
  const chart = renderToStaticMarkup(
    createElement(InvestmentHistoryCharts, { history: data, currency: "BRL" })
  )
  assert.doesNotMatch(chart, /Posição zerada/)
  const timeline = renderToStaticMarkup(
    createElement(InvestmentTimeline, {
      events: data.events,
      trades: [],
      currency: "BRL",
      accountName,
      onSelect() {},
      onEdit() {},
      onRepeat() {},
      onDelete() {},
      registerAction() {},
    })
  )
  // The row says it is a day trade; no "após 0 dias".
  assert.match(timeline, /Day trade · Posição zerada</)
})

test("a distribution that went ex on the closing day stays in the closed cycle", () => {
  // Newest first, as the history lists them.
  const events = [
    { id: "trade:9", trade_id: 9, type: "buy", date: "2024-06-03" },
    {
      id: "action:8",
      status: "received",
      type: "dividend",
      date: "2024-03-01",
      ex_date: "2024-03-01",
    },
    {
      id: "trade:7",
      trade_id: 7,
      type: "sell",
      date: "2024-03-01",
      position_closed: true,
    },
    { id: "trade:6", trade_id: 6, type: "sell", date: "2024-02-28" },
  ]
  // The gap sits above the dividend, not between it and the sale.
  assert.deepEqual([...closedCycleStarts(events)], [1])
  // A distribution paid later but ex before the sale belongs to it too.
  events[1] = { ...events[1], date: "2024-03-20", ex_date: "2024-02-29" }
  assert.deepEqual([...closedCycleStarts(events)], [1])
  // One that went ex after the sale opens the next cycle.
  events[1] = { ...events[1], ex_date: "2024-03-04" }
  assert.deepEqual([...closedCycleStarts(events)], [2])
})
