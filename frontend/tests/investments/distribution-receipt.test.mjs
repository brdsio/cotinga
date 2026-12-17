import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup as renderMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"
import "../support/tsx-loader.mjs"

const renderToStaticMarkup = (element) => plainMoney(renderMarkup(element))

const { DistributionReceipt } =
  await import("../../components/investments/distribution-receipt.tsx")

test("receipt action requires an eligible quantity and stays contextual", () => {
  const event = {
    id: "event:1",
    type: "jcp",
    date: "2025-01-10",
    eligible_quantity: null,
    status: "unconfirmed",
  }
  const render = () =>
    renderToStaticMarkup(
      createElement(DistributionReceipt, { event, onComplete: async () => {} })
    )
  assert.equal(render(), "")
  event.eligible_quantity = "100"
  assert.match(render(), /Editar recebimento/)
  event.status = "received"
  assert.match(render(), /Editar recebimento/)
})
