import assert from "node:assert/strict"
import test from "node:test"
import {
  activityFailures,
  activityRows,
  activityText,
  preparingSteps,
  pricesBusy,
  queuedNames,
  walletActivity,
} from "../../lib/investments/portfolio-activity.ts"

const now = new Date("2026-11-27T17:40:00Z") // 14:40 in Brasília.

const group = (overrides = {}) => ({
  total: 0,
  done: 0,
  failed: 0,
  waiting: 0,
  quotes_pending: false,
  queued: [],
  ...overrides,
})

const status = (overrides = {}) => ({
  instrument_id: 1,
  ticker: "PETR4",
  asset_class: "equity",
  status: "ready",
  stage: null,
  stage_detail: null,
  progress_done: null,
  progress_total: null,
  documents_pending: 0,
  documents_checking: false,
  last_success_at: null,
  last_error: null,
  trades_checking: 0,
  trades_failed: [],
  ...overrides,
})

const activity = (queue = {}, instruments = [status()]) => ({
  queue: {
    busy: false,
    running: null,
    groups: { open: group(), closed: group() },
    failures: [],
    started_at: null,
    last_completed_at: null,
    steps: [],
    ...queue,
  },
  instruments,
})

test("the quote of the minute is not announced: it only reloads the positions", () => {
  const quotes = activity({
    busy: true,
    running: {
      instrument_id: 1,
      ticker: "PETR4",
      kind: "quote",
      group: "open",
    },
    groups: {
      open: group({ quotes_pending: true }),
      closed: group(),
    },
    last_completed_at: "2026-11-27T17:35:00Z",
  })
  assert.deepEqual(activityText(quotes, now), {
    text: "Última atualização às 14:35",
    tone: "muted",
  })
  assert.ok(pricesBusy(quotes))
  assert.deepEqual(activityRows(quotes), [])
  const waitingQuotes = activity({
    busy: true,
    groups: { open: group({ quotes_pending: true }), closed: group() },
  })
  assert.ok(pricesBusy(waitingQuotes))
  assert.equal(activityText(waitingQuotes, now), null)
})

test("the line names the full sync that runs, with its place in the group", () => {
  const running = activity({
    busy: true,
    running: {
      instrument_id: 1,
      ticker: "PETR4",
      kind: "sync",
      group: "open",
    },
    groups: {
      open: group({ total: 12, done: 2, waiting: 9 }),
      closed: group(),
    },
  })
  assert.deepEqual(activityText(running, now), {
    text: "Atualizando ações",
    tone: "muted",
  })
  assert.ok(pricesBusy(running))
  assert.deepEqual(activityRows(running), [
    {
      key: "open",
      label: "Em carteira",
      detail: "PETR4 · cotações · 3 de 12",
      state: "running",
      name: "PETR4",
    },
  ])
})

test("the closed ones wait for the wallet and are named when their turn comes", () => {
  const waiting = activity({
    busy: true,
    running: { instrument_id: 1, ticker: "PETR4", kind: "sync", group: "open" },
    groups: {
      open: group({ total: 3, done: 0, waiting: 2 }),
      closed: group({ total: 30, waiting: 30 }),
    },
  })
  assert.deepEqual(
    activityRows(waiting).map((row) => [row.label, row.detail, row.state]),
    [["Em carteira", "PETR4 · cotações · 1 de 3", "running"]]
  )
  // The wallet does not watch what was sold: with the closed ones running,
  // the line rests on the last update.
  const closed = walletActivity(
    activity(
      {
        busy: true,
        running: {
          instrument_id: 9,
          ticker: "VALE3",
          kind: "sync",
          group: "closed",
        },
        groups: {
          open: group({ total: 3, done: 3 }),
          closed: group({ total: 30, done: 4, waiting: 25 }),
        },
        last_completed_at: "2026-11-27T17:35:00Z",
      },
      [
        status(),
        status({ instrument_id: 9, ticker: "VALE3", status: "syncing" }),
      ]
    ),
    [1]
  )
  assert.equal(activityText(closed, now).text, "Última atualização às 14:35")
  assert.ok(!pricesBusy(closed))
  assert.deepEqual(
    activityRows(closed).map((row) => [row.label, row.detail, row.state]),
    [["Em carteira", "3 atualizados", "done"]]
  )
  // Encerrados follows that group, and only its own instruments.
  const sold = walletActivity(
    activity(
      {
        busy: true,
        running: {
          instrument_id: 9,
          ticker: "VALE3",
          kind: "sync",
          group: "closed",
        },
        groups: {
          open: group({ total: 3, done: 3 }),
          closed: group({ total: 30, done: 4, waiting: 25 }),
        },
      },
      [
        status({ status: "syncing" }),
        status({ instrument_id: 9, ticker: "VALE3", status: "syncing" }),
      ]
    ),
    [9],
    "closed"
  )
  assert.equal(
    activityText(sold, now, null, "closed").text,
    "Atualizando ações"
  )
  assert.ok(pricesBusy(sold, "closed"))
  assert.deepEqual(
    activityRows(sold, "closed").map((row) => [
      row.label,
      row.detail,
      row.state,
    ]),
    [["Encerrados", "VALE3 · cotações · 5 de 30", "running"]]
  )
})

test("documents on their way are not the wallet's business: only prices are", () => {
  const documents = activity({ last_completed_at: "2026-11-27T17:35:00Z" }, [
    status({ documents_pending: 2 }),
    status({ instrument_id: 2, ticker: "VALE3", documents_checking: true }),
  ])
  assert.equal(activityText(documents, now).text, "Última atualização às 14:35")
  assert.ok(!pricesBusy(documents))
  assert.deepEqual(activityRows(documents), [])
})

test("a sync asked for elsewhere is the wallet's too", () => {
  const syncing = activity({}, [
    status({ status: "syncing", stage: "history" }),
  ])
  // The line names the kind of investment; the popover, the investment.
  assert.equal(activityText(syncing, now).text, "Atualizando ações")
  assert.equal(activityRows(syncing)[0].detail, "PETR4 · cotações")
  // Only prices are named, never the trades check or the notices.
  const official = activity({}, [
    status({
      status: "syncing",
      stage: "official_prices",
      stage_detail: "2026",
      progress_done: 0,
      progress_total: 1,
    }),
  ])
  assert.equal(
    activityRows(official)[0].detail,
    "PETR4 · cotações · 2026 · 1 de 1 ano"
  )
  const notices = activity({}, [
    status({ status: "syncing", stage: "notices", documents_checking: true }),
  ])
  assert.equal(activityRows(notices)[0].detail, "PETR4 · cotações")
  const pending = activity({}, [status({ status: "pending" })])
  assert.equal(activityText(pending, now).text, "Atualizando ações")
})

test("a sync asked for elsewhere replaces the group's finished row", () => {
  const both = activity(
    { groups: { open: group(), closed: group({ total: 2, done: 2 }) } },
    [status({ status: "syncing", stage: "history" })]
  )
  const rows = activityRows(both, "closed")
  assert.equal(rows.length, 1)
  assert.equal(rows[0].state, "running")
  assert.equal(rows[0].detail, "PETR4 · cotações")
})

test("a failure takes the line once nothing runs, and the queue's and the syncs' are both listed", () => {
  const one = activity({
    failures: [
      {
        instrument_id: 1,
        ticker: "PETR4",
        message: "Não foi possível atualizar a cotação.",
      },
    ],
    last_completed_at: "2026-11-27T17:35:00Z",
  })
  assert.deepEqual(activityText(one, now), {
    text: "Falha ao atualizar PETR4 · Não foi possível atualizar a cotação.",
    tone: "failed",
  })
  const many = activity({ failures: one.queue.failures }, [
    status(),
    status({
      instrument_id: 2,
      ticker: "XXXX3",
      status: "error",
      last_error: "Código não encontrado nas fontes de cotação.",
    }),
  ])
  assert.equal(
    activityText(many, now).text,
    "Falha ao atualizar 2 investimentos"
  )
  assert.deepEqual(
    activityFailures(many).map((item) => item.ticker),
    ["PETR4", "XXXX3"]
  )
})

test("in the clear, the line says when the data was last updated", () => {
  const today = activity({ last_completed_at: "2026-11-27T17:35:00Z" })
  assert.deepEqual(activityText(today, now), {
    text: "Última atualização às 14:35",
    tone: "muted",
  })
  const yesterday = activity({ last_completed_at: "2026-11-26T21:35:00Z" })
  assert.equal(
    activityText(yesterday, now).text,
    "Última atualização em 26/11, 18:35"
  )
  // Before any round ends in this session, the quotes on the screen say when.
  assert.equal(
    activityText(activity(), now, "2026-11-27T17:20:00Z").text,
    "Última atualização às 14:20"
  )
  assert.equal(
    activityText(null, now, "2026-11-27T17:20:00Z").text,
    "Última atualização às 14:20"
  )
  assert.equal(activityText(activity(), now), null)
})

test("the wallet says it is up to date while the closed ones still run", () => {
  const closedRunning = activity({
    running: { instrument_id: 9, ticker: "VALE3", kind: "sync", group: "closed" },
    groups: {
      open: group({ total: 1, done: 1, completed_at: "2026-11-27T17:35:00Z" }),
      closed: group({ total: 1, completed_at: "2026-11-26T21:35:00Z" }),
    },
    last_completed_at: "2026-11-26T21:35:00Z",
  })
  assert.equal(
    activityText(closedRunning, now, null, "open").text,
    "Última atualização às 14:35"
  )
})

test("a fund reads by its name and the month of quotas being read", () => {
  const fund = status({
    ticker: "BTG Pactual Hedge FIF RF · Subclasse A",
    status: "syncing",
    stage: "fund_quotes",
    stage_detail: "10/2026",
    progress_done: 8,
    progress_total: 10,
  })
  const syncing = activity(
    {
      busy: true,
      running: {
        instrument_id: 1,
        ticker: "BTG Pactual Hedge FIF RF · Subclasse A",
        kind: "sync",
        group: "open",
      },
      groups: { open: group({ total: 7, done: 2 }), closed: group() },
    },
    [fund]
  )
  assert.equal(
    activityRows(syncing)[0].detail,
    "BTG Pactual Hedge FIF RF · Subclasse A · cotas de 10/2026 · 3 de 7"
  )
})

test("the popover names who waits, only the page's, up to five", () => {
  const queued = [10, 11, 12, 13, 14, 15, 16].map((id) => ({
    instrument_id: id,
    ticker: id === 10 ? "Tesouro IPCA+ 2045" : `ATIV${id}`,
  }))
  const waiting = activity({
    busy: true,
    groups: {
      open: group({ total: 7, waiting: 7, queued }),
      closed: group(),
    },
  })
  assert.deepEqual(queuedNames(waiting), {
    names: ["Tesouro IPCA+ 2045", "ATIV11", "ATIV12", "ATIV13", "ATIV14"],
    more: 2,
  })
  // A page sees only its own investments in the list.
  assert.deepEqual(queuedNames(walletActivity(waiting, [10, 16])), {
    names: ["Tesouro IPCA+ 2045", "ATIV16"],
    more: 0,
  })
  assert.deepEqual(queuedNames(waiting, "closed"), { names: [], more: 0 })
})

test("the day's downloads show from the start, on every page", () => {
  const steps = [
    { name: "preços do Tesouro Direto", state: "done" },
    { name: "cadastro de fundos da CVM", state: "running" },
    { name: "cadastro de instituições do Banco Central", state: "running" },
    { name: "informes de CRI e CRA da CVM", state: "waiting" },
  ]
  const downloading = activity({ busy: true, steps })
  // Only that data is on its way: the popover has no list of downloads.
  assert.deepEqual(activityText(downloading, now), {
    text: "Baixando dados",
    tone: "muted",
  })
  assert.deepEqual(
    activityText(walletActivity(downloading, [], "closed"), now, null, "closed")
      .text,
    "Baixando dados"
  )
  assert.deepEqual(preparingSteps(downloading), steps)
  // Who waits for its files is named from the start, the line unchanged.
  const announced = activity({
    busy: true,
    steps,
    groups: {
      open: group({ queued: [{ instrument_id: 7, ticker: "Tesouro Selic 2029" }] }),
      closed: group(),
    },
  })
  assert.equal(activityText(announced, now).text, "Baixando dados")
  assert.deepEqual(queuedNames(announced), {
    names: ["Tesouro Selic 2029"],
    more: 0,
  })
  // A sync that runs meanwhile takes the line; the downloads stay listed.
  const syncing = activity(
    {
      busy: true,
      steps,
      running: {
        instrument_id: 1,
        ticker: "PETR4",
        kind: "sync",
        group: "open",
      },
      groups: { open: group({ total: 3 }), closed: group() },
    },
    [status({ status: "syncing" })]
  )
  assert.equal(activityText(syncing, now).text, "Atualizando ações")
  // All over: nothing left to list.
  const over = activity({
    steps: steps.map((step) => ({ ...step, state: "done" })),
  })
  assert.deepEqual(preparingSteps(over), [])
})

test("the line names the kind of investment being updated", () => {
  const fund = status({
    ticker: "Aurora Valor FIF",
    asset_class: "fund",
    status: "syncing",
  })
  const bond = status({
    instrument_id: 2,
    ticker: "Tesouro IPCA+ 2045",
    asset_class: "government_bond",
  })
  const running = activity(
    {
      busy: true,
      running: {
        instrument_id: 1,
        ticker: fund.ticker,
        kind: "sync",
        group: "open",
      },
      groups: {
        open: group({
          total: 2,
          waiting: 1,
          queued: [{ instrument_id: 2, ticker: bond.ticker }],
        }),
        closed: group(),
      },
    },
    [fund, bond]
  )
  assert.equal(activityText(running, now).text, "Atualizando fundos")
  // Between two syncs: the next one's kind.
  const between = activity(
    {
      busy: true,
      groups: {
        open: group({
          total: 2,
          done: 1,
          waiting: 1,
          queued: [{ instrument_id: 2, ticker: bond.ticker }],
        }),
        closed: group(),
      },
    },
    [{ ...fund, status: "ready" }, bond]
  )
  assert.equal(activityText(between, now).text, "Atualizando Tesouro Direto")
})
