"use client"

import { useCallback } from "react"
import { useSearchParams } from "next/navigation"

/**
 * The open tab, kept in the address (`?view=…`) so that a reload, a link or
 * an agent in the browser opens the same one. The first view is the default
 * and stays out of the address, as does anything unknown. Switching replaces
 * the entry: "Voltar" leaves the page instead of undoing tabs.
 */
export function useViewParam<View extends string>(views: readonly View[]) {
  const wanted = useSearchParams()?.get("view")
  const view = views.find((item) => item === wanted) ?? views[0]
  const setView = useCallback(
    (next: View) => {
      const url = new URL(window.location.href)
      if (next === views[0]) url.searchParams.delete("view")
      else url.searchParams.set("view", next)
      window.history.replaceState(null, "", `${url.pathname}${url.search}`)
    },
    [views]
  )
  return [view, setView] as const
}
