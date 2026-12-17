import assert from "node:assert/strict"
import test from "node:test"
import { groupRows } from "../../lib/investments/position-groups.ts"

const row = (id, value, group = null) => ({ id, value, group })
const groupOf = (item) =>
  item.group ? { key: item.group, name: `Grupo ${item.group}` } : null
const merge = (rows, name) => ({
  id: name,
  value: rows.reduce((sum, item) => sum + item.value, 0),
  group: null,
})
const byValue = (rows) => [...rows].sort((a, b) => b.value - a.value)

test("titles of a group become one row, sorted by its total", () => {
  const rows = [row(1, 50), row(2, 30, "a"), row(3, 40, "a"), row(4, 60)]
  const items = groupRows(rows, groupOf, merge, byValue)
  assert.deepEqual(
    items.map((item) => (item.kind === "group" ? item.name : item.row.id)),
    ["Grupo a", 4, 1]
  )
  assert.equal(items[0].merged.value, 70)
  // Its titles, shown when it expands, in the table's order.
  assert.deepEqual(
    items[0].rows.map((item) => item.id),
    [3, 2]
  )
})

test("a title alone in its group stays a plain row", () => {
  const items = groupRows(
    [row(1, 10, "a"), row(2, 20)],
    groupOf,
    merge,
    byValue
  )
  assert.deepEqual(
    items.map((item) => [item.kind, item.row?.id]),
    [
      ["row", 2],
      ["row", 1],
    ]
  )
})
