import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"
import "../support/tsx-loader.mjs"

const { AppRouterContext } =
  await import("next/dist/shared/lib/app-router-context.shared-runtime.js")
const { TooltipProvider } = await import("../../components/ui/tooltip.tsx")
const { InvestmentNavigationProvider } =
  await import("../../components/shell/investment-navigation.tsx")
const { LiquidityView } =
  await import("../../components/reports/liquidity-view.tsx")
const { RedemptionTermsForm } =
  await import("../../components/reports/redemption-terms-dialog.tsx")

const router = { push() {}, replace() {}, refresh() {}, prefetch() {} }
const render = (element) =>
  plainMoney(
    renderToStaticMarkup(
      createElement(
        AppRouterContext.Provider,
        { value: router },
        createElement(
          InvestmentNavigationProvider,
          null,
          createElement(TooltipProvider, null, element)
        )
      )
    )
  )
const fund = (overrides = {}) => ({
  instrument_id: 1,
  name: "Fundo Exemplo",
  asset_class: "fund",
  value: "200",
  rule: "missing_terms",
  days: null,
  conversion_days: null,
  business_days: true,
  terms_source: null,
  available_on: null,
  bucket: "unknown",
  ...overrides,
})
const view = (items) =>
  render(
    createElement(LiquidityView, {
      portfolios: [{ id: 1, name: "Pessoal" }],
      data: {
        portfolio_id: null,
        as_of: "2026-12-15",
        total: String(items.reduce((sum, item) => sum + Number(item.value), 0)),
        buckets: items.map((item) => ({ key: item.bucket, value: item.value })),
        items,
      },
    })
  )
const timed = fund({
  instrument_id: 2,
  value: "800",
  rule: "settlement",
  days: 1,
  terms_source: "cvm",
  available_on: "2026-12-16",
  bucket: "d1",
})

test("a fund without terms is one line of notice, out of the cumulative share", () => {
  const html = view([timed, fund()])
  assert.match(html, /1 fundo sem prazo de resgate/)
  assert.match(html, /200,00/)
  assert.match(html, /Informar prazo/)
  assert.doesNotMatch(html, /<input/)
  // Only the dated money adds up.
  assert.equal((html.match(/<\/\w+> acumulado/g) ?? []).length, 1)
  assert.match(html, /Sem data, fora do acumulado/)
  assert.doesNotMatch(view([timed]), /sem prazo de resgate|Sem data/)
})

test("the terms form names one fund, asks for it among several and opens on what was typed", () => {
  const form = (funds) =>
    render(
      createElement(RedemptionTermsForm, {
        funds,
        onCancel() {},
        onPendingChange() {},
        onSaved() {},
      })
    )
  assert.match(form([fund()]), /<p>Fundo Exemplo<\/p>/)
  assert.match(form([fund(), timed]), /Escolha o fundo/)
  const typed = form([
    fund({ terms_source: "user", conversion_days: 30, days: 32 }),
  ])
  assert.match(typed, /name="conversion_days"[^>]*value="30"/)
  assert.match(typed, /name="payment_days"[^>]*value="32"/)
})

test("a closed fund is known to have no date, so nothing asks for it", () => {
  const html = view([
    timed,
    fund({ rule: "closed", terms_source: "user", bucket: "closed" }),
  ])
  assert.match(html, /Sem resgate/)
  assert.match(html, /Sem data, fora do acumulado/)
  assert.doesNotMatch(html, /Informar prazo|Prazo não informado/)
  const form = render(
    createElement(RedemptionTermsForm, {
      funds: [
        fund({
          rule: "closed",
          terms_source: "user",
          closes_on: "2031-06-30",
        }),
      ],
      onCancel() {},
      onPendingChange() {},
      onSaved() {},
    })
  )
  assert.match(form, /name="closes_on"[^>]*value="30\/06\/2031"/)
  assert.doesNotMatch(form, /name="(conversion|payment)_days"/)
})
