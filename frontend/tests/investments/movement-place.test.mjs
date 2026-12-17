import assert from "node:assert/strict"
import test from "node:test"
import {
  accountLabel,
  isPlace,
  movementRequest,
  openingPlace,
  placeChoiceLabel,
  placeKey,
  placeLabel,
  placesOf,
  settleChoice,
  severalPortfolios,
} from "../../lib/investments/movement-place.ts"

const account = (id, name, nickname = null) => ({
  id,
  institution: name ? { id: name, name } : null,
  default_currency: "BRL",
  nickname,
  created_at: "2026-01-01T00:00:00Z",
})
const portfolios = [
  { id: 1, name: "Pessoal", created_at: "" },
  { id: 2, name: "Família", created_at: "" },
]
const accounts = [
  account(10, "Inter"),
  account(11, "Rico", "Conta antiga"),
  account(12, null),
]

test("the server's holdings become places with a stable key", () => {
  const places = placesOf([
    { portfolio_id: 1, investment_account_id: 10 },
    { portfolio_id: 2, investment_account_id: 11 },
  ])
  assert.deepEqual(places, [
    { portfolioId: 1, accountId: 10 },
    { portfolioId: 2, accountId: 11 },
  ])
  assert.equal(placeKey(places[0]), "1:10")
  assert.deepEqual(placesOf(null), [])
  assert.ok(isPlace(places[1], "2", "11"))
  assert.ok(!isPlace(places[1], "2", "10"))
})

test("settling keeps the choice still offered, takes the only one, else none", () => {
  const kept = (item) => item.accountId === 11
  assert.deepEqual(
    settleChoice(
      [
        { portfolioId: 1, accountId: 10 },
        { portfolioId: 1, accountId: 11 },
      ],
      kept
    ),
    { portfolioId: 1, accountId: 11 }
  )
  assert.deepEqual(settleChoice([{ portfolioId: 2, accountId: 10 }], kept), {
    portfolioId: 2,
    accountId: 10,
  })
  assert.equal(
    settleChoice(
      [
        { portfolioId: 1, accountId: 10 },
        { portfolioId: 2, accountId: 12 },
      ],
      kept
    ),
    null
  )
  assert.equal(settleChoice([], kept), null)
})

test("labels name the platform, its nickname and, among several portfolios, the portfolio", () => {
  assert.equal(accountLabel(accounts[0]), "Inter")
  assert.equal(accountLabel(accounts[1]), "Rico · Conta antiga")
  assert.equal(accountLabel(accounts[2]), "Conta sem instituição")
  const same = [
    { portfolioId: 1, accountId: 10 },
    { portfolioId: 1, accountId: 11 },
  ]
  const across = [
    { portfolioId: 1, accountId: 10 },
    { portfolioId: 2, accountId: 11 },
  ]
  assert.equal(severalPortfolios(same), false)
  assert.equal(severalPortfolios(across), true)
  assert.equal(severalPortfolios(null), false)
  assert.equal(
    placeLabel(same[1], portfolios, accounts, false),
    "Rico · Conta antiga"
  )
  assert.equal(
    placeLabel(across[1], portfolios, accounts, true),
    "Família · Rico · Conta antiga"
  )
  assert.equal(
    placeLabel({ portfolioId: 1, accountId: 99 }, portfolios, accounts, false),
    "Plataforma não disponível"
  )
  assert.equal(placeChoiceLabel(false), "Plataforma")
  assert.equal(placeChoiceLabel(true), "Portfólio e plataforma")
})

test("a new movement posts with its submission id; an edit patches with its version", () => {
  assert.deepEqual(movementRequest("/api/funds/movements", undefined, "abc"), {
    path: "/api/funds/movements",
    method: "POST",
    identity: { submission_id: "abc" },
  })
  assert.deepEqual(
    movementRequest("/api/funds/movements", { id: 7, version: 3 }, "abc"),
    {
      path: "/api/funds/movements/7",
      method: "PATCH",
      identity: { version: 3 },
    }
  )
})

test("the form opens on the movement's place, then the page's, then the only choice", () => {
  const one = [{ id: 10 }]
  assert.deepEqual(
    openingPlace(
      { portfolio_id: 2, investment_account_id: 11 },
      { portfolioId: 1, accountId: 10 },
      portfolios,
      accounts
    ),
    { portfolioId: "2", accountId: "11" }
  )
  assert.deepEqual(
    openingPlace(
      undefined,
      { portfolioId: 1, accountId: null },
      portfolios,
      one
    ),
    { portfolioId: "1", accountId: "10" }
  )
  assert.deepEqual(openingPlace(undefined, {}, portfolios, accounts), {
    portfolioId: "",
    accountId: "",
  })
  assert.deepEqual(openingPlace(undefined, {}, [portfolios[0]], one), {
    portfolioId: "1",
    accountId: "10",
  })
})
