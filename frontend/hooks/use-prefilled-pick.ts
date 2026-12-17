"use client"

import { useEffect, useRef } from "react"
import { matchAsset } from "@/lib/investments/register-link"

export type PrefilledPick<T> = {
  /** The search the picker runs, for the asset as typed; null when the
   * registry it searches is not ready yet. */
  search: (signal: AbortSignal) => Promise<T[] | null>
  codes: (item: T) => (string | null | undefined)[]
  names: (item: T) => (string | null | undefined)[]
  /** What the picker does when the investor picks the item. */
  pick: (item: T) => void
  /** Why nothing was picked: shown where the picker shows its errors. */
  missed: (message: string) => void
}

/**
 * The asset an address names (`?asset=`), picked once as the investor
 * would pick it: the same search, the same handler. When the search finds
 * none, or several that would do, the picker stays empty with the reason.
 */
export function usePrefilledPick<T>(
  asset: string | undefined,
  options: PrefilledPick<T>
) {
  const latest = useRef(options)
  useEffect(() => {
    latest.current = options
  })
  const done = useRef(false)
  useEffect(() => {
    if (!asset || done.current) return
    done.current = true
    const controller = new AbortController()
    void (async () => {
      const { search, codes, names, pick, missed } = latest.current
      try {
        const items = await search(controller.signal)
        if (controller.signal.aborted) return
        if (items == null) {
          missed(
            `O cadastro ainda está sendo baixado: busque "${asset}" em instantes.`
          )
          return
        }
        const item = matchAsset(items, asset, codes, names)
        if (item) pick(item)
        else
          missed(
            items.length
              ? `Mais de um resultado para "${asset}": escolha pela busca.`
              : `Nenhum resultado para "${asset}": confira e escolha pela busca.`
          )
      } catch {
        if (!controller.signal.aborted)
          latest.current.missed(
            `Não foi possível buscar "${asset}": escolha pela busca.`
          )
      }
    })()
    return () => {
      controller.abort()
      // Strict mode runs the effect twice: the second run searches again.
      done.current = false
    }
  }, [asset])
}
