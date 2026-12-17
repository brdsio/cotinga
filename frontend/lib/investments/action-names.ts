// The accessible names of the history's row menus. Each says which operation
// it acts on, so that a screen reader or an agent in the browser tells two
// purchases of the same day apart without looking at the rest of the row.

/**
 * "Ações da compra de 100 PETR4 em 10/12/2026 na plataforma XP". `what`
 * brings its own article ("da compra…", "do resgate…").
 */
export function operationActions({
  what,
  date,
  account,
}: {
  what: string
  date: string
  account?: string | null
}) {
  return `Ações ${what} em ${date}${account ? ` na plataforma ${account}` : ""}`
}

/**
 * The names of a whole list by key. Records that would read the same get
 * their place among themselves, in the list's order: "(1 de 2)".
 */
export function distinctNames<Key extends string | number>(
  items: { key: Key; name: string }[]
) {
  const totals = new Map<string, number>()
  for (const { name } of items) totals.set(name, (totals.get(name) ?? 0) + 1)
  const seen = new Map<string, number>()
  return new Map<Key, string>(
    items.map(({ key, name }): [Key, string] => {
      const total = totals.get(name)!
      if (total === 1) return [key, name]
      const place = (seen.get(name) ?? 0) + 1
      seen.set(name, place)
      return [key, `${name} (${place} de ${total})`]
    })
  )
}

/** The id of an operation's menu button, where focus returns from its dialogs. */
export const movementActionsId = (id: number) => `movement-actions-${id}`

/** The operation's menu button, or the fallback once the row is gone. */
export function movementActionsFocus(
  id: number | null | undefined,
  fallback: HTMLElement | null
) {
  return (
    (id != null ? document.getElementById(movementActionsId(id)) : null) ??
    fallback
  )
}
