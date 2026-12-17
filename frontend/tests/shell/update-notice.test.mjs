import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import "../support/tsx-loader.mjs"

const { UpdateNotice, updateCommand } =
  await import("../../components/shell/update-notice.tsx")
const { SidebarProvider } = await import("../../components/ui/sidebar.tsx")

const render = (version) =>
  renderToStaticMarkup(
    createElement(
      SidebarProvider,
      null,
      createElement(UpdateNotice, { version })
    )
  )

const update = {
  version: "0.2.0",
  url: "https://github.com/brdsio/cotinga/releases/tag/v0.2.0",
  published_on: "2026-12-19",
}

test("the menu names the newer release", () => {
  const html = render({ version: "0.1.0", docker: false, update })
  assert.match(html, /Nova versão: 0\.2\.0/)
})

test("no notice when the running version is the latest or unknown", () => {
  assert.doesNotMatch(
    render({ version: "0.2.0", docker: false, update: null }),
    /Nova versão/
  )
  assert.doesNotMatch(render(null), /Nova versão/)
})

test("the update command follows how Cotinga runs", () => {
  assert.equal(updateCommand(true), "git pull\ndocker compose up --build -d")
  assert.match(updateCommand(false), /^git pull\n/)
  assert.match(updateCommand(false), /uv sync/)
  assert.match(updateCommand(false), /npm install/)
})
