import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup as renderMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"
import "../support/tsx-loader.mjs"
import { walletPosition } from "../support/investment-fixtures.mjs"

const renderToStaticMarkup = (element) => plainMoney(renderMarkup(element))

const { TooltipProvider } = await import("../../components/ui/tooltip.tsx")
const { PositionRow, PositionSummary } =
  await import("../../components/investments/position-row.tsx")

test("wallet rows group the quote below the current value", () => {
  const render = (position, portfolioValue = "300") =>
    renderToStaticMarkup(
      createElement(
        TooltipProvider,
        null,
        createElement(
          "table",
          null,
          createElement(
            "tbody",
            null,
            createElement(PositionRow, {
              position,
              portfolioValue,
              detailsHref: "/investments/1",
            })
          )
        )
      )
    )
  const html = render(walletPosition())
  const cells = [...html.matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map(
    (match) => match[1]
  )
  assert.equal(cells.length, 4)
  assert.match(cells[0], /\+9,09%/)
  assert.doesNotMatch(cells[0], /R\$/)
  assert.match(cells[1], /120,00/)
  assert.match(cells[1], /12,00/)
  assert.doesNotMatch(cells[1], /14:30/)
  assert.match(cells[2], /\+R\$\s22,00/)
  assert.match(cells[3], /40,00%/)
  const missing = render(
    walletPosition({ daily_change: null, daily_change_percentage: null }),
    null
  )
  assert.equal((missing.match(/Indisponível/g) ?? []).length, 2)
  // Bought today: no earlier value to compare, so a dash.
  const bought = render(
    walletPosition({
      daily_change: null,
      daily_change_percentage: null,
      daily_change_applies: false,
    })
  )
  assert.match(
    bought.match(/<td[^>]*>([\s\S]*?)<\/td>/)[1],
    /—.*Sem valor anterior/
  )
  assert.doesNotMatch(bought, /Indisponível/)
})

test("daily change shows its date only when it is older than the latest session", () => {
  const render = (latestChangeDate) =>
    renderToStaticMarkup(
      createElement(
        TooltipProvider,
        null,
        createElement(
          "table",
          null,
          createElement(
            "tbody",
            null,
            createElement(PositionRow, {
              position: walletPosition({ daily_change_date: "2025-01-08" }),
              portfolioValue: "300",
              detailsHref: "/investments/1",
              latestChangeDate,
            })
          )
        )
      )
    )
  const cell = (html) => [...html.matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)][0][1]
  assert.match(cell(render("2025-01-09")), /em 08\/01\/2025/)
  assert.doesNotMatch(cell(render("2025-01-08")), /em 08\/01\/2025/)
  assert.match(cell(render("2025-01-08")), /tabindex="0"/)
  assert.doesNotMatch(render("2025-01-08"), /title="Variação/)
})

test("wallet metrics include distributions in gain and use the same order as details", () => {
  const html = renderToStaticMarkup(
    // The percentage is the API's time-weighted return of the positions.
    createElement(PositionSummary, {
      positions: [walletPosition()],
      percentage: "0.22",
    })
  )
  assert.deepEqual(
    [...html.matchAll(/<dt[^>]*>(.*?)<\/dt>/g)].map((match) => match[1]),
    ["Valor atual", "Valor investido", "Resultado", "Proventos"]
  )
  assert.match(html, /\+R\$.*22,00/)
  assert.match(html, /\+22,00%/)
  assert.match(html, />R\$.*2,00<\/dd>/)
  const loss = renderToStaticMarkup(
    createElement(PositionSummary, {
      positions: [walletPosition({ economic_result: "-10" })],
      percentage: null,
    })
  )
  assert.match(html, /\+22,00%.* · inclui proventos<\/dd>/)
  assert.match(loss, />Resultado<\/dt>/)
  assert.match(loss, /−R\$/)
})
