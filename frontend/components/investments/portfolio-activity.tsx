"use client"

import { useEffect, useRef, useSyncExternalStore } from "react"
import { AlertTriangle, Loader2 } from "lucide-react"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { StepIcon, time } from "@/components/investments/market-data-status"
import type { MarketDataActivity } from "@/lib/api"
import {
  type ActivityGroup,
  activityFailures,
  activityRows,
  activityText,
  groupCompletedAt,
  preparingSteps,
  pricesBusy,
  queuedNames,
  walletActivity,
} from "@/lib/investments/portfolio-activity"
import { cn } from "@/lib/utils"
import { api } from "@/lib/client"

// The activity lives outside the page's state: a poll redraws only the
// line, never the table.
let snapshot: MarketDataActivity | null | undefined
const listeners = new Set<() => void>()

function publish(next: MarketDataActivity | null) {
  if (JSON.stringify(snapshot ?? null) === JSON.stringify(next)) return
  snapshot = next
  listeners.forEach((listener) => listener())
}

// Between the end of a round and the table showing it, the line keeps
// saying what it updated: "Última atualização" never sits over old rows.
let settling: string | null = null

function setSettling(next: string | null) {
  if (settling === next) return
  settling = next
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** The page asks for its quotes this often while open and visible. */
const REFRESH_EVERY = 60_000
/** The positions are reloaded this often while prices arrive. */
const RELOAD_EVERY = 3_000
/** With nothing of the page's on its way, the queue is still looked at
 * this often, so a round that starts shows from its first item. */
const IDLE_LOOK_EVERY = 15_000

/** Asks for the quotes of the listed investments on opening and every
 * minute after (the server decides whether B3 is open), and follows the
 * update queue while anything is on its way. `onProgress` reloads the
 * positions as prices arrive; `onSettled` once everything is in. */
export function useQuoteRefresh({
  instrumentIds,
  heldIds,
  syncingIds = [],
  group = "open",
  onProgress,
  onSettled,
}: {
  /** The listed investments whose quotes are asked for (none in Encerrados:
   * the page only follows the queue). */
  instrumentIds: number[]
  /** The page's investments: the only ones it follows. */
  heldIds: number[]
  /** Those the table shows as still updating: their end is looked for
   * closely, and reloads the table even when the page never saw it run. */
  syncingIds?: number[]
  /** The queue's group the page follows. */
  group?: ActivityGroup
  onProgress: () => void
  /** Reloads what the round changed; the line waits for its promise. */
  onSettled: () => unknown
}) {
  const progress = useRef(onProgress)
  const settled = useRef(onSettled)
  const held = useRef(heldIds)
  const shownSyncing = useRef(syncingIds)
  const lookNow = useRef<(() => void) | null>(null)
  useEffect(() => {
    progress.current = onProgress
    settled.current = onSettled
    held.current = heldIds
    shownSyncing.current = syncingIds
  }, [onProgress, onSettled, heldIds, syncingIds])
  // An investment just registered enters the table after the look its save
  // asked for, which did not know it yet: look again. Before the effect
  // below, which looks by itself whenever it starts.
  const syncingKey = [...syncingIds].sort((a, b) => a - b).join(",")
  useEffect(() => {
    if (syncingKey) lookNow.current?.()
  }, [syncingKey])
  const key = [...instrumentIds].sort((a, b) => a - b).join(",")
  useEffect(() => {
    let stopped = false
    let poll: number | undefined
    let lastAsked = 0
    let lastReload = 0
    let wasBusy = false
    let reloading = false
    // The round last seen complete: a round so quick that it ends before
    // the request answers still brings prices in.
    let lastCompleted: string | null | undefined
    let wasWatching = false
    // What the line said while busy: kept until the table has the data.
    let busyText = "Atualizando"
    const ids = key ? key.split(",").map(Number) : []
    const follow = (activity: MarketDataActivity | null) => {
      if (stopped) return
      if (activity) publish(activity)
      const own = activity
        ? walletActivity(activity, held.current, group)
        : null
      const busy = pricesBusy(own, group)
      if (busy && own)
        busyText = activityText(own, new Date(), null, group)?.text ?? busyText
      const now = Date.now()
      if (busy && now - lastReload >= RELOAD_EVERY) {
        lastReload = now
        progress.current()
      }
      const completed = groupCompletedAt(activity, group)
      const justEnded =
        completed != null &&
        completed !== lastCompleted &&
        (lastCompleted !== undefined ||
          Date.parse(completed) >= lastAsked - REFRESH_EVERY)
      if (activity) lastCompleted = completed
      // Over on the server, still updating on the table. A reload on its
      // way is waited for: another would only take its place.
      const behind =
        !!own &&
        own.instruments.some(
          (item) =>
            shownSyncing.current.includes(item.instrument_id) &&
            item.status !== "pending" &&
            item.status !== "syncing"
        )
      if (!busy && (wasBusy || justEnded || (behind && !reloading))) {
        lastReload = now
        reloading = true
        setSettling(busyText)
        void Promise.resolve(settled.current()).finally(() => {
          reloading = false
          if (!stopped) setSettling(null)
        })
      }
      wasBusy = busy
      // The day's downloads are followed as closely as the prices, without
      // reloading the positions: nothing on the table changes with them.
      const watching = busy || behind || preparingSteps(activity).length > 0
      window.clearTimeout(poll)
      poll = window.setTimeout(
        look,
        watching
          ? 2000
          : activity == null && wasWatching
            ? 5000
            : IDLE_LOOK_EVERY
      )
      if (activity) wasWatching = watching
    }
    const look = async () => {
      // A hidden tab waits: coming back asks at once (visibilitychange).
      if (document.visibilityState !== "visible" && !wasWatching) return
      try {
        follow(await api<MarketDataActivity>("/api/market-data/activity"))
      } catch {
        follow(null) // The line keeps its last state; look again later.
      }
    }
    const ask = async () => {
      lastAsked = Date.now()
      if (!ids.length) return void look() // Nothing to ask for: only follow.
      try {
        follow(
          await api<MarketDataActivity>("/api/market-data/refresh", {
            method: "POST",
            body: { instrument_ids: ids },
          })
        )
      } catch {
        follow(null)
      }
    }
    const askIfDue = () => {
      if (document.visibilityState !== "visible") return
      if (Date.now() - lastAsked >= REFRESH_EVERY - 500) void ask()
    }
    // Back on the tab: the quotes when due, the queue at least.
    const onVisible = () => {
      if (document.visibilityState !== "visible") return
      if (Date.now() - lastAsked >= REFRESH_EVERY - 500) void ask()
      else void look()
    }
    void ask()
    lookNow.current = () => void look()
    const timer = window.setInterval(askIfDue, REFRESH_EVERY)
    const wake = () => void look()
    document.addEventListener("visibilitychange", onVisible)
    window.addEventListener("cotinga:market-data", wake)
    return () => {
      stopped = true
      lookNow.current = null
      setSettling(null)
      window.clearInterval(timer)
      window.clearTimeout(poll)
      document.removeEventListener("visibilitychange", onVisible)
      window.removeEventListener("cotinga:market-data", wake)
    }
  }, [key, group])
}

/** The line under the title of Investimentos: what is being updated (every
 * source, what is held before what was sold), the last failure, or when the
 * data was last updated. Always there, so the page never jumps; it opens
 * the queue. */
export function PortfolioActivityLine({
  initial,
  heldIds,
  group = "open",
  fallbackUpdatedAt,
}: {
  /** The activity the page came with: the line is there from the first paint. */
  initial: MarketDataActivity | null
  /** The page's investments: the others are not its business. */
  heldIds: number[]
  /** The queue's group the page follows: the wallet, or the closed ones. */
  group?: ActivityGroup
  /** When a quote on the screen was last asked for, before any round ends. */
  fallbackUpdatedAt?: string | null
}) {
  const polled = useSyncExternalStore(
    subscribe,
    () => snapshot,
    () => undefined
  )
  const reloading = useSyncExternalStore(
    subscribe,
    () => settling,
    () => null
  )
  const raw = polled !== undefined ? polled : initial
  const activity = raw ? walletActivity(raw, heldIds, group) : raw
  const steps = preparingSteps(activity)
  const working = pricesBusy(activity, group) || steps.length > 0
  const computed = activityText(activity, new Date(), fallbackUpdatedAt, group)
  // The round ended but the table is still loading it: still updating.
  const line =
    reloading && !working && computed?.tone !== "failed"
      ? { text: reloading, tone: "muted" as const }
      : computed
  if (!line) return null
  const failed = line.tone === "failed"
  const busy = working || (reloading != null && !failed)
  const rows = activity ? activityRows(activity, group) : []
  // What still runs or waits; a finished group says nothing more than the
  // last complete update.
  const active = rows.filter((row) => row.state !== "done")
  const completed = groupCompletedAt(activity, group)
  const queued = queuedNames(activity, group)
  const failures = activityFailures(activity)
  // Screen readers hear the change of state, not every ticker that goes by.
  const announcement = busy
    ? "Atualizando"
    : failed
      ? "Falha ao atualizar"
      : "Atualizado"
  return (
    <Popover>
      <PopoverTrigger
        render={
          <button
            type="button"
            className={cn(
              "flex w-fit items-center gap-2 rounded-sm text-left text-sm outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring",
              failed ? "text-destructive" : "text-muted-foreground"
            )}
          />
        }
      >
        {failed ? (
          <AlertTriangle aria-hidden="true" className="size-3.5" />
        ) : busy ? (
          <Loader2
            aria-hidden="true"
            className="size-3.5 animate-spin motion-reduce:animate-none"
          />
        ) : null}
        <span aria-hidden="true">{line.text}</span>
        <span role="status" className="sr-only">
          {announcement}
        </span>
      </PopoverTrigger>
      <PopoverContent className="w-80">
        {active.length || queued.names.length ? (
          // No group label, step nor count: the investment being updated
          // stands out, the ones still waiting follow in grey.
          <ol className="grid gap-1.5 text-sm">
            {active.map((row) =>
              row.state === "running" ? (
                <li key={row.key} className="flex gap-2">
                  <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
                    <StepIcon state="running" />
                  </span>
                  <span>{row.name ?? row.detail}</span>
                </li>
              ) : null
            )}
            {queued.names.map((name, index) => (
              <li
                key={`queued-${index}-${name}`}
                className="pl-6 text-muted-foreground"
              >
                {name}
              </li>
            ))}
            {queued.more ? (
              <li className="pl-6 text-muted-foreground">
                e mais {queued.more}
              </li>
            ) : !queued.names.length &&
              active.length &&
              active.every((row) => row.state === "waiting") ? (
              <li className="text-muted-foreground">{active[0].detail}</li>
            ) : null}
          </ol>
        ) : steps.length ? (
          <p className="text-sm text-muted-foreground">
            Baixando os dados do dia.
          </p>
        ) : !failures.length && !completed ? (
          <p className="text-sm text-muted-foreground">
            Nada na fila de atualização.
          </p>
        ) : null}
        {failures.length ? (
          <ul
            className={cn(
              "grid gap-1 text-sm text-destructive",
              active.length || steps.length ? "mt-3 border-t pt-3" : undefined
            )}
          >
            {failures.map((item) => (
              <li key={item.instrument_id}>
                {item.ticker} · {item.message}
              </li>
            ))}
          </ul>
        ) : null}
        {completed ? (
          <p
            className={cn(
              "text-sm text-muted-foreground",
              (active.length || steps.length || failures.length) &&
                "mt-3 border-t pt-3"
            )}
          >
            Última atualização completa em {time(completed)}
          </p>
        ) : null}
      </PopoverContent>
    </Popover>
  )
}
