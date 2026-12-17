"use client"

import { useEffect, useRef, useSyncExternalStore } from "react"
import { AlertTriangle, Check, Circle, Loader2 } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { historyDate } from "@/lib/investments/history"
import { cn } from "@/lib/utils"
import type { MarketDataStatus } from "@/lib/api"
import { apiResult } from "@/lib/client"

export type { MarketDataStatus }

const STAGES = [
  "history",
  "official_prices",
  "verification",
  "notices",
] as const
type StepState = "done" | "running" | "waiting"

export function isBusy(status: MarketDataStatus | null | undefined) {
  return (
    !!status &&
    (status.status === "pending" ||
      status.status === "syncing" ||
      status.documents_pending > 0 ||
      status.documents_checking ||
      status.trades_checking > 0)
  )
}

// The status lives outside the page's state: a poll redraws only the
// components that read it (the status line, the trade alerts), never the
// page and its chart.
let snapshot: Record<number, MarketDataStatus | null> = {}
const listeners = new Set<() => void>()

function publish(instrumentId: number, next: MarketDataStatus | null) {
  if (JSON.stringify(snapshot[instrumentId] ?? null) === JSON.stringify(next))
    return
  snapshot = { ...snapshot, [instrumentId]: next }
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** The latest status of an instrument (redraws only its readers). */
export function useMarketDataStatus(instrumentId: number) {
  return useSyncExternalStore(
    subscribe,
    () => snapshot[instrumentId] ?? null,
    () => null
  )
}

/** Polls the sync of one instrument while anything is still on its way,
 * and calls onSettled when something arrives (to reload the page data). */
export function useMarketDataPolling(
  instrumentId: number,
  onSettled?: () => void
) {
  const settled = useRef(onSettled)
  useEffect(() => {
    settled.current = onSettled
  }, [onSettled])
  useEffect(() => {
    let timer: number | undefined
    let stopped = false
    let last: { busy: boolean; stage: string | null } = {
      busy: false,
      stage: null,
    }
    const tick = async () => {
      window.clearTimeout(timer)
      try {
        const response = await apiResult<MarketDataStatus[]>(
          "/api/market-data/status"
        )
        if (stopped) return
        if (!response.ok) throw new Error(String(response.status))
        const items = response.body as MarketDataStatus[]
        if (stopped) return
        const next =
          items.find((item) => item.instrument_id === instrumentId) ?? null
        publish(instrumentId, next)
        const busy = isBusy(next)
        // Something arrived (Yahoo's history, official closes, documents): show it.
        if (last.busy && (!busy || next?.stage !== last.stage))
          settled.current?.()
        last = { busy, stage: next?.stage ?? null }
        if (busy) timer = window.setTimeout(tick, 2000)
      } catch {
        // Try again a little later; the line keeps its last state.
        if (!stopped) timer = window.setTimeout(tick, 5000)
      }
    }
    void tick()
    const wake = () => void tick()
    window.addEventListener("cotinga:market-data", wake)
    return () => {
      stopped = true
      window.clearTimeout(timer)
      window.removeEventListener("cotinga:market-data", wake)
    }
  }, [instrumentId])
}

/** A fund has one step: CVM's daily quotas, file by file. */
function fundSteps(status: MarketDataStatus) {
  const ready = status.status === "ready" || status.status === "error"
  const files =
    status.stage === "fund_quotes" && status.progress_total
      ? status.stage_detail
        ? `${status.stage_detail} · ${status.progress_done! + 1} de ${status.progress_total}`
        : null
      : null
  return [
    {
      label: "Cotas da CVM",
      detail: files,
      state: (ready
        ? "done"
        : status.status === "pending"
          ? "waiting"
          : "running") as StepState,
    },
  ]
}

/** A Tesouro Direto bond has one step: the Treasury's prices and payments. */
function bondSteps(status: MarketDataStatus) {
  const ready = status.status === "ready" || status.status === "error"
  return [
    {
      label: "Preços do Tesouro",
      detail: null,
      state: (ready
        ? "done"
        : status.status === "pending"
          ? "waiting"
          : "running") as StepState,
    },
  ]
}

function steps(status: MarketDataStatus) {
  if (status.stage === "fund_quotes") return fundSteps(status)
  if (status.stage === "bond_prices") return bondSteps(status)
  const ready = status.status === "ready" || status.status === "error"
  const current =
    status.status === "syncing" ? STAGES.indexOf(status.stage ?? "history") : -1
  const state = (index: number): StepState =>
    ready
      ? "done"
      : status.status === "pending"
        ? "waiting"
        : index < current
          ? "done"
          : index === current
            ? "running"
            : "waiting"
  const years =
    status.stage === "official_prices" && status.progress_total
      ? status.stage_detail
        ? `${status.stage_detail} · ${status.progress_done! + 1} de ${status.progress_total} anos`
        : `${status.progress_total} ${status.progress_total === 1 ? "ano" : "anos"}`
      : null
  // One step for every quote source: the day's quote and history, then
  // the official closes (with their years).
  const quotes: StepState =
    state(1) === "done"
      ? "done"
      : state(0) === "running" || state(1) === "running"
        ? "running"
        : "waiting"
  return [
    { label: "Cotações", detail: years, state: quotes },
    {
      label: "Verificação das operações",
      detail:
        status.trades_failed.length > 0
          ? `${status.trades_failed.length} a conferir`
          : status.trades_checking > 0 && ready
            ? "Aguardando as cotações"
            : null,
      state: (status.trades_checking > 0 && ready
        ? "running"
        : state(2)) as StepState,
    },
    {
      label: "Proventos",
      detail:
        status.documents_pending > 0
          ? `${status.documents_pending} ${status.documents_pending === 1 ? "divulgação" : "divulgações"} na fila`
          : status.documents_checking
            ? "Buscando novas divulgações"
            : null,
      state: (status.documents_pending > 0 || status.documents_checking
        ? ready
          ? "running"
          : "waiting"
        : state(3)) as StepState,
    },
  ]
}

export function StepIcon({ state }: { state: StepState }) {
  if (state === "done")
    return <Check aria-hidden="true" className="size-4 text-primary" />
  if (state === "running")
    return (
      <Loader2
        aria-hidden="true"
        className="size-4 animate-spin text-muted-foreground motion-reduce:animate-none"
      />
    )
  return (
    <Circle aria-hidden="true" className="size-3 text-muted-foreground/50" />
  )
}

export const time = (value: string) =>
  new Date(value).toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  })

/** The page's own sync state, as a status, before any poll. */
function provisional(
  instrumentId: number,
  initial: string | undefined
): MarketDataStatus | null {
  if (initial !== "pending" && initial !== "syncing") return null
  return {
    instrument_id: instrumentId,
    ticker: "",
    asset_class: "equity",
    status: initial,
    stage: null,
    stage_detail: null,
    progress_done: null,
    progress_total: null,
    documents_pending: 0,
    documents_checking: false,
    last_success_at: null,
    last_error: null,
    trades_checking: 0,
    trades_failed: [],
  }
}

/** One quiet line under the title while something is on its way (or failed);
 * it opens the steps. Nothing when everything is up to date. */
export function MarketDataStatusLine({
  instrumentId,
  fund = false,
  bond = false,
  initial,
}: {
  instrumentId: number
  /** A fund or pension plan: only CVM's quotas, no B3 checks or notices. */
  fund?: boolean
  /** A Tesouro Direto bond: only the Treasury's prices. */
  bond?: boolean
  /** The sync state the page came with (`history.sync_status`): shown until
   * the first poll answers, so the line is there from the first paint
   * instead of pushing the page down a moment later. */
  initial?: string
}) {
  const polled = useSyncExternalStore(
    subscribe,
    () => (instrumentId in snapshot ? snapshot[instrumentId] : undefined),
    () => undefined
  )
  const status =
    polled !== undefined ? polled : provisional(instrumentId, initial)
  if (!status) return null
  const failed = status.status === "error"
  const busy = isBusy(status)
  if (!busy && !failed) return null
  const list = fund
    ? fundSteps(status)
    : bond
      ? bondSteps(status)
      : steps(status)
  const running =
    list.find((step) => step.state === "running") ??
    list.find((step) => step.state === "waiting")
  const text = failed
    ? `Falha ao atualizar · ${status.last_error ?? "tente novamente"}`
    : status.status === "pending"
      ? "Na fila de atualização"
      : running
        ? `Atualizando ${running.label.toLowerCase()}${running.detail ? ` · ${running.detail}` : ""}`
        : "Atualizando"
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
        ) : (
          <Loader2
            aria-hidden="true"
            className="size-3.5 animate-spin motion-reduce:animate-none"
          />
        )}
        <span aria-live="polite">{text}</span>
      </PopoverTrigger>
      <PopoverContent className="w-80">
        <ol className="grid gap-3">
          {list.map((step) => (
            <li key={step.label} className="flex gap-3">
              <span className="mt-0.5 flex size-4 items-center justify-center">
                <StepIcon state={step.state} />
              </span>
              <span className="grid gap-0.5">
                <span
                  className={
                    step.state === "waiting"
                      ? "text-muted-foreground"
                      : undefined
                  }
                >
                  {step.label}
                </span>
                {step.detail ? (
                  <span className="text-sm text-muted-foreground">
                    {step.detail}
                  </span>
                ) : null}
              </span>
            </li>
          ))}
        </ol>
        {status.last_success_at ? (
          <p className="mt-3 border-t pt-3 text-sm text-muted-foreground">
            Última atualização completa em {time(status.last_success_at)}
          </p>
        ) : null}
      </PopoverContent>
    </Popover>
  )
}

/** Trades B3's quotes contradict: the investor fixes the date or the code. */
export function TradeCheckAlerts({
  instrumentId,
  onEdit,
}: {
  instrumentId: number
  onEdit: (tradeId: number) => void
}) {
  const status = useMarketDataStatus(instrumentId)
  if (!status?.trades_failed.length) return null
  return (
    <div className="grid gap-3">
      {status.trades_failed.map((item) => (
        // One sentence and its action, as docs/interface.md asks of a notice. No close
        // button: it goes away when the trade is fixed.
        <Alert key={item.id}>
          <AlertTriangle aria-hidden="true" />
          <AlertDescription>
            <p>
              {item.message ??
                `A B3 não confirma a operação de ${historyDate(item.trade_date)}.`}{" "}
              <Button
                variant="link"
                className="h-auto p-0 align-baseline"
                onClick={() => onEdit(item.id)}
              >
                Editar operação
              </Button>
            </p>
          </AlertDescription>
        </Alert>
      ))}
    </div>
  )
}
