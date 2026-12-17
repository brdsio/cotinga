/** Rows of a positions table, with the titles of a group gathered in one
 * row (bank titles of the same product, issuer and indexer), which expands
 * into them. */

export type GroupOf = { key: string; name: string }

export type TableItem<T> =
  | { kind: "row"; row: T }
  | { kind: "group"; key: string; name: string; rows: T[]; merged: T }

/**
 * Groups of two or more rows become one merged row, sorted among the others
 * by its totals; its titles keep the table's order. A row alone in its group
 * stays a plain row.
 */
export function groupRows<T>(
  rows: T[],
  groupOf: (row: T) => GroupOf | null,
  merge: (rows: T[], name: string) => T,
  sortRows: (rows: T[]) => T[]
): TableItem<T>[] {
  const groups = new Map<string, { name: string; rows: T[] }>()
  for (const row of rows) {
    const group = groupOf(row)
    if (!group) continue
    const entry = groups.get(group.key) ?? { name: group.name, rows: [] }
    entry.rows.push(row)
    groups.set(group.key, entry)
  }
  const singles = rows.filter((row) => {
    const group = groupOf(row)
    return !group || (groups.get(group.key)?.rows.length ?? 0) < 2
  })
  const merged = new Map<T, { key: string; name: string; rows: T[] }>()
  for (const [key, entry] of groups) {
    if (entry.rows.length < 2) continue
    merged.set(merge(entry.rows, entry.name), {
      key,
      name: entry.name,
      rows: sortRows(entry.rows),
    })
  }
  return sortRows([...singles, ...merged.keys()]).map((row) => {
    const group = merged.get(row)
    return group
      ? { kind: "group" as const, ...group, merged: row }
      : { kind: "row" as const, row }
  })
}
