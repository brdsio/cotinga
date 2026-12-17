import assert from "node:assert/strict"
import test from "node:test"
import "../support/tsx-loader.mjs"

const { agentGuide } = await import("../../lib/investments/agent-guide.ts")
const { parseRegisterLink } =
  await import("../../lib/investments/register-link.ts")

test("every example address in the agent guide opens its form", () => {
  const addresses = agentGuide().match(/^\/investments\?\S+$/gm)
  assert.equal(addresses.length, 7)
  for (const address of addresses) {
    const query = Object.fromEntries(new URL(address, "http://x").searchParams)
    const link = parseRegisterLink(query)
    assert.ok(link, address)
    assert.ok(link.asset && link.date, address)
  }
})

test("the guide tells the agent to check what is recorded first", () => {
  const guide = agentGuide()
  assert.match(guide, /\/api\/movements\?start=/)
  assert.match(guide, /Abrir não grava nada/)
  assert.match(guide, /aria-invalid="true"/)
  assert.match(guide, /data-movement-id/)
  assert.match(guide, /Ver dados/)
})
