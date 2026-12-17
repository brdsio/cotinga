import assert from "node:assert/strict"
import test from "node:test"
import "../support/tsx-loader.mjs"

const { investmentMoney } = await import("../../lib/investments/format.ts")
const { subtractReceiptValues } =
  await import("../../lib/investments/receipt-values.ts")
const { distributionDates } = await import("../../lib/investments/history.ts")

test("currency and unit precision follow the data without excessive common decimals", () => {
  assert.match(investmentMoney("62.12345678", "BRL", true), /62,12$/)
  assert.match(investmentMoney("0.74813", "BRL", true), /0,74813$/)
  assert.match(investmentMoney("123.456", "USD"), /US\$/)
  assert.match(investmentMoney("123.456", "EUR"), /€/)
  assert.equal(subtractReceiptValues("65", "11.375"), "53.625")
  assert.equal(subtractReceiptValues("0.00000009", "0.00000001"), "0.00000008")
  assert.equal(subtractReceiptValues("10", "11"), "")
  assert.equal(subtractReceiptValues("35.708030", "5"), "30.70803")
  assert.equal(subtractReceiptValues("35.708030", "0"), "35.70803")
})

test("a distribution names its ex-date and its payment", () => {
  const event = {
    id: "d",
    type: "jcp",
    date: "2025-12-22",
    ex_date: "2025-12-22",
  }
  assert.equal(
    distributionDates({ ...event, payment_date: "2026-03-20" }, "2026-11-13"),
    "Data-ex 22/12/2025 · pagamento 20/03/2026"
  )
  assert.equal(
    distributionDates({ ...event, payment_date: "2026-12-21" }, "2026-11-13"),
    "Data-ex 22/12/2025 · a receber em 21/12/2026"
  )
  assert.equal(
    distributionDates({ ...event, payment_date: null }, "2026-11-13"),
    "Data-ex 22/12/2025"
  )
  assert.equal(
    distributionDates(
      {
        ...event,
        recognition: "manual",
        received_date: "2026-03-23",
        payment_date: "2026-03-20",
      },
      "2026-11-13"
    ),
    "Data-ex 22/12/2025 · recebido em 23/03/2026"
  )
})
