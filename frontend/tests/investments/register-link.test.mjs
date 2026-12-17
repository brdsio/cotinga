import assert from "node:assert/strict"
import test from "node:test"
import "../support/tsx-loader.mjs"

const {
  linkDate,
  linkNumber,
  linkPlace,
  matchAsset,
  parseRegisterLink,
  registerLinkHref,
} = await import("../../lib/investments/register-link.ts")

test("an address without a known form opens none", () => {
  assert.equal(parseRegisterLink({}), null)
  assert.equal(parseRegisterLink({ register: "crypto" }), null)
})

test("a stock purchase reads every field, in Brazilian or plain notation", () => {
  assert.deepEqual(
    parseRegisterLink({
      register: "listed",
      operation: "buy",
      asset: " PETR4 ",
      date: "03/12/2026",
      quantity: "100",
      price: "38,50",
      fees: "1.234,56",
      portfolio: "Aposentadoria",
      account: "XP",
    }),
    {
      segment: "listed",
      product: "fund",
      kind: "debenture",
      operation: "buy",
      asset: "PETR4",
      date: "2026-12-03",
      quantity: "100",
      price: "38.50",
      fees: "1234.56",
      portfolio: "Aposentadoria",
      account: "XP",
    }
  )
})

test("each class's own word for buying and selling is understood", () => {
  const operation = (register, value) =>
    parseRegisterLink({ register, operation: value }).operation
  assert.equal(operation("funds", "subscription"), "buy")
  assert.equal(operation("funds", "redemption"), "sell")
  assert.equal(operation("government-bonds", "sale"), "sell")
  assert.equal(operation("bank-securities", "application"), "buy")
  assert.equal(operation("listed", "anything"), "buy")
  // A payment is only a CRI's or CRA's.
  assert.equal(operation("securitized", "payment"), "payment")
  assert.equal(operation("debentures", "payment"), "buy")
})

test("pension plans, certificates and bank titles name their kind", () => {
  const pension = parseRegisterLink({
    register: "pension",
    plan: "vgbl",
    regime: "regressive",
  })
  assert.deepEqual(
    [pension.segment, pension.product, pension.plan, pension.regime],
    ["funds", "pension", "VGBL", "regressive"]
  )
  const certificate = parseRegisterLink({
    register: "corporate-debt",
    kind: "securitized",
  })
  assert.equal(certificate.kind, "securitized")
  const bank = parseRegisterLink({
    register: "bank-securities",
    product: "lci",
    indexer: "CDI",
    rate: "98%",
    maturity: "2028-01-17",
    daily: "true",
  })
  assert.deepEqual(
    [bank.bankProduct, bank.indexer, bank.rate, bank.maturity, bank.daily],
    ["LCI", "cdi", "98", "2028-01-17", true]
  )
})

test("dates and numbers that do not exist are dropped, not guessed", () => {
  assert.equal(linkDate("31/02/2026"), undefined)
  assert.equal(linkDate("2026-13-01"), undefined)
  assert.equal(linkDate("ontem"), undefined)
  assert.equal(linkNumber("abc"), undefined)
  assert.equal(linkNumber("-5"), undefined)
  assert.equal(linkNumber("R$ 1.000,00"), "1000.00")
})

test("an asset is matched by code or CNPJ first, then by name", () => {
  const funds = [
    { cnpj: "11.111.111/0001-11", name: "Alfa Renda Fixa" },
    { cnpj: "22.222.222/0001-22", name: "Alfa Renda Fixa Plus" },
    { cnpj: "33.333.333/0001-33", name: "Beta Ações" },
  ]
  const codes = (item) => [item.cnpj]
  const names = (item) => [item.name]
  assert.equal(matchAsset(funds, "22222222000122", codes, names), funds[1])
  assert.equal(matchAsset(funds, "alfa renda fixa", codes, names), funds[0])
  assert.equal(matchAsset(funds, "beta acoes", codes, names), funds[2])
  // A bank is keyed by its CNPJ's root: the full CNPJ finds it.
  const banks = [{ cnpj: "60.701.190", name: "Itaú Unibanco" }]
  assert.equal(matchAsset(banks, "60.701.190/0001-04", codes, names), banks[0])
  // Two funds contain "Alfa": the investor picks.
  assert.equal(matchAsset(funds, "Alfa", codes, names), null)
})

test("the portfolio and the platform are found by id or by name", () => {
  const portfolios = [
    { id: 1, name: "Principal" },
    { id: 2, name: "Aposentadoria" },
  ]
  const accounts = [
    {
      id: 7,
      nickname: null,
      institution: { name: "XP Investimentos", aliases: ["XP"] },
    },
    { id: 8, nickname: "Conta PJ", institution: { name: "Itaú", aliases: [] } },
  ]
  assert.deepEqual(
    linkPlace(
      { portfolio: "aposentadoria", account: "xp" },
      portfolios,
      accounts
    ),
    { portfolioId: 2, accountId: 7 }
  )
  assert.deepEqual(
    linkPlace({ portfolio: "1", account: "Conta PJ" }, portfolios, accounts),
    { portfolioId: 1, accountId: 8 }
  )
  assert.deepEqual(linkPlace({ portfolio: "Outro" }, portfolios, accounts), {
    portfolioId: undefined,
    accountId: undefined,
  })
})

test("the address the help page shows opens the same form back", () => {
  const link = {
    segment: "funds",
    product: "pension",
    kind: "debenture",
    operation: "sell",
    asset: "12.345.678/0001-90",
    date: "2026-12-01",
    amount: "500.00",
    plan: "PGBL",
  }
  const href = registerLinkHref(link)
  assert.ok(href.startsWith("/investments?register=funds&product=pension"))
  const query = Object.fromEntries(new URL(href, "http://x").searchParams)
  assert.deepEqual(parseRegisterLink(query), link)
})
