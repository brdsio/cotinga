import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup as renderMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"
import { root } from "../support/tsx-loader.mjs"
import { history } from "../support/investment-fixtures.mjs"

const renderToStaticMarkup = (element) => plainMoney(renderMarkup(element))

const { AppRouterContext } =
  await import("next/dist/shared/lib/app-router-context.shared-runtime.js")
const { ListedDetailsView } =
  await import("../../components/listed/details-view.tsx")
const { PageHeader } = await import("../../components/shared/page-header.tsx")

test("investment details replace stale values, chart and history with skeletons until synchronization finishes", () => {
  for (const status of ["pending", "syncing", "ready", "error"]) {
    const initial = {
      instrument_id: 1,
      ticker: "TEST3",
      currency: "BRL",
      components: [],
      trades: [],
      position: null,
      history: {
        ...history(),
        sync_status: status,
        events: [
          {
            id: "distribution",
            type: "dividend",
            status: "received",
            date: "2025-01-10",
            net_amount: "12",
            note: "Conferido",
            withholding: "2",
          },
        ],
      },
    }
    const html = renderToStaticMarkup(
      createElement(
        AppRouterContext.Provider,
        { value: { push() {}, replace() {}, refresh() {}, prefetch() {} } },
        createElement(ListedDetailsView, {
          initial,
          overview: { portfolios: [], accounts: [] },
          sort: { field: "ticker", direction: "ascending" },
        })
      )
    )
    if (["pending", "syncing"].includes(status)) {
      for (const label of [
        "Atualizando valores da posição",
        "Atualizando gráfico do investimento",
        "Atualizando histórico de operações e proventos",
      ])
        assert(html.includes(label))
      assert.match(html, /data-slot="skeleton"/)
      assert.doesNotMatch(html, /Conferido|1\.000,00/)
    } else {
      assert.match(html, /Conferido/)
      assert.doesNotMatch(html, /Atualizando valores da posição/)
    }
    assert.doesNotMatch(html, /Operação salva\. A posição foi recalculada/)
  }
})

test("charts remove technical headers and financial endpoint labels in source", () => {
  const source = readFileSync(
    resolve(root, "components/investments/history-charts.tsx"),
    "utf8"
  )
  assert.doesNotMatch(
    source,
    /Desde \$\{|latest\.intraday|last\[key\]|textAnchor="end"/
  )
  assert.doesNotMatch(source, /aria-label="Séries financeiras"/)
  assert.doesNotMatch(source, />\s*Mercado\s*</)
  assert.doesNotMatch(source, />\s*Custo\s*</)
  const page = readFileSync(
    resolve(root, "components/listed/details-view.tsx"),
    "utf8"
  )
  assert(page.indexOf("Sobre os dados") > page.indexOf("<InvestmentTimeline"))
  assert.doesNotMatch(source, /Sobre os dados/)
})

test("details show only the ticker without an instrument editor", () => {
  const source = readFileSync(
    resolve(root, "components/listed/details-view.tsx"),
    "utf8"
  )
  assert.doesNotMatch(
    source,
    /detail-instrument-type|Confirmar tipo|Tipo do instrumento|<select/
  )
  assert.doesNotMatch(
    source,
    /InstrumentActions|ml-3 text-sm font-normal text-muted-foreground/
  )
  assert.match(source, /title=\{data\.ticker\}/)
  const html = renderToStaticMarkup(
    createElement(PageHeader, {
      title: "IVVB11",
      actions: null,
    })
  )
  assert.match(html, /IVVB11/)
  assert.doesNotMatch(html, />ETF</)
  assert.doesNotMatch(html, /badge|<select|<button/)
})
