import assert from "node:assert/strict"
import test from "node:test"
import "../support/tsx-loader.mjs"
import { render, unmount, runEffectsOf } from "../support/effect-hooks.mjs"

runEffectsOf("/components/investments/portfolio-activity.tsx")
const { useQuoteRefresh } =
  await import("../../components/investments/portfolio-activity.tsx")

const realSetImmediate = setImmediate
async function settle() {
  for (let i = 0; i < 15; i++)
    await new Promise((done) => realSetImmediate(done))
}

const group = () => ({
  total: 0,
  done: 0,
  failed: 0,
  waiting: 0,
  quotes_pending: false,
  queued: [],
  completed_at: "2026-11-27T10:00:00Z",
})

/** Investimentos with one share, where a new investment is registered: its
 * sync takes `syncMs` and each reload of the table, `reloadMs`. Returns what
 * the table says of its sync a minute later, and how often it reloaded. */
async function register(
  t,
  { assetClass, syncMs, reloadMs = 300, end = "ready" }
) {
  t.mock.timers.enable({
    apis: ["setTimeout", "setInterval", "Date"],
    now: Date.parse("2026-11-27T17:40:00Z"),
  })
  const page = { visibilityState: "visible", cookie: "" }
  globalThis.document = Object.assign(new EventTarget(), page)
  globalThis.window = Object.assign(new EventTarget(), {
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
  })
  let savedAt = null
  const onServer = () => [
    {
      instrument_id: 1,
      ticker: "AAAA3",
      asset_class: "equity",
      status: "ready",
    },
    ...(savedAt == null
      ? []
      : [
          {
            instrument_id: 2,
            ticker: "NOVO",
            asset_class: assetClass,
            status: Date.now() - savedAt < syncMs ? "syncing" : end,
          },
        ]),
  ]
  t.mock.method(globalThis, "fetch", async () =>
    Response.json({
      queue: {
        busy: false,
        running: null,
        groups: { open: group(), closed: group() },
        failures: [],
        started_at: null,
        last_completed_at: null,
        steps: [],
      },
      instruments: onServer(),
    })
  )
  let table = onServer()
  let reloads = 0
  // As in the page, only the latest load writes.
  let latest = 0
  const load = async () => {
    reloads++
    const request = ++latest
    const rows = onServer()
    await new Promise((done) => setTimeout(done, reloadMs))
    if (request !== latest) return
    table = rows
    draw()
  }
  const draw = () =>
    render(() =>
      useQuoteRefresh({
        instrumentIds: table
          .filter((item) => item.asset_class === "equity")
          .map((item) => item.instrument_id),
        heldIds: table.map((item) => item.instrument_id),
        syncingIds: table
          .filter((item) => item.status === "syncing")
          .map((item) => item.instrument_id),
        onProgress: load,
        onSettled: load,
      })
    )
  const pass = async (ms) => {
    for (let elapsed = 0; elapsed < ms; elapsed += 100) {
      t.mock.timers.tick(100)
      await settle()
    }
  }
  draw()
  await pass(4000)
  savedAt = Date.now()
  window.dispatchEvent(new Event("cotinga:market-data"))
  void load()
  await pass(60_000)
  unmount()
  return { shown: table[1]?.status, reloads }
}

for (const [name, assetClass] of [
  ["um fundo novo", "fund"],
  ["um título novo do Tesouro", "government_bond"],
  ["uma debênture nova", "corporate_bond"],
  ["uma ação nova", "equity"],
])
  for (const syncMs of [200, 5_000, 20_000])
    test(`registrar ${name} mostra o preço que chega em ${syncMs / 1000} s`, async (t) => {
      const { shown } = await register(t, { assetClass, syncMs })
      assert.equal(shown, "ready")
    })

test("a busca que falha também chega à tabela, sem recarregar para sempre", async (t) => {
  const { shown, reloads } = await register(t, {
    assetClass: "fund",
    syncMs: 5_000,
    end: "error",
  })
  assert.equal(shown, "error")
  assert.ok(reloads <= 5, `${reloads} recargas`)
})

test("uma recarga demorada não é atropelada pela consulta seguinte", async (t) => {
  const { shown } = await register(t, {
    assetClass: "fund",
    syncMs: 200,
    reloadMs: 5_000,
  })
  assert.equal(shown, "ready")
})
