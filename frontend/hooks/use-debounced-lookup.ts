"use client"

import { useEffect, useRef } from "react"

export type Lookup<T> = {
  /** Milliseconds after the last change before the request goes out. */
  delay?: number
  /** The request. The signal aborts it when the key changes or the form
   * unmounts. It may answer at once (null: nothing to ask this time). */
  fetch: (signal: AbortSignal) => Promise<T> | T
  /** The answer, only while it is still the current request. */
  apply: (result: T) => void
  /** A failure that is not an abort (the network, a throw). Nothing by default. */
  failed?: () => void
}

/**
 * A lookup the form runs when its inputs change: debounced, aborted when the
 * inputs change again, and applied only if it is still the current one.
 *
 * `key` names the inputs of the request (`"PETR4|2026-03-02"`); null means
 * there is nothing to look up and the previous state stays as it is. What
 * `apply` reads besides the answer (a field the investor edited, a flag)
 * comes from the latest render, not from the one that started the request.
 */
export function useDebouncedLookup<T>(key: string | null, lookup: Lookup<T>) {
  const latest = useRef(lookup)
  useEffect(() => {
    latest.current = lookup
  })
  useEffect(() => {
    if (key == null) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      let result: T
      try {
        result = await latest.current.fetch(controller.signal)
      } catch {
        if (!controller.signal.aborted) latest.current.failed?.()
        return
      }
      if (controller.signal.aborted) return
      latest.current.apply(result)
    }, latest.current.delay ?? 250)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [key])
}
