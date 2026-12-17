import type { MarketDataActivity, MarketDataStatus } from "@/lib/api"

export type ActivityRow = {
  key: ActivityGroup
  label: string
  detail: string | null
  state: "done" | "running" | "waiting"
  /** Running: the investment being updated, as the popover names it. */
  name?: string
}

export type ActivityFailure = {
  instrument_id: number
  ticker: string
  message: string
}

const timeZone = "America/Sao_Paulo"
const dayFormat = new Intl.DateTimeFormat("pt-BR", {
  timeZone,
  day: "2-digit",
  month: "2-digit",
})
const timeFormat = new Intl.DateTimeFormat("pt-BR", {
  timeZone,
  hour: "2-digit",
  minute: "2-digit",
})

/** "às 14:35" today, "em 26/11, 18:35" another day; null without an instant. */
export function activityTime(value: string | null | undefined, now: Date) {
  if (!value) return null
  const instant = new Date(value)
  if (Number.isNaN(instant.getTime())) return null
  return dayFormat.format(instant) === dayFormat.format(now)
    ? `às ${timeFormat.format(instant)}`
    : `em ${dayFormat.format(instant)}, ${timeFormat.format(instant)}`
}

const syncing = (item: MarketDataStatus) =>
  item.status === "pending" || item.status === "syncing"

/** Prices (or histories) on their way: the line polls and the positions
 * are reloaded meanwhile. The documents (proventos) do not count here:
 * Investimentos is about prices; each investment's page follows them. */
export function pricesBusy(
  activity: MarketDataActivity | null | undefined,
  group: ActivityGroup = "open"
) {
  return (
    !!activity &&
    (activity.queue.running?.group === group ||
      activity.queue.groups[group].waiting > 0 ||
      activity.queue.groups[group].quotes_pending ||
      activity.instruments.some(syncing))
  )
}

/** The queue's group a page follows: "open" in Investimentos (what is
 * held), "closed" in Encerrados (what was sold, updated after). */
export type ActivityGroup = "open" | "closed"

/** The activity as one page sees it: only its instruments (when known)
 * and only its group of the queue. Investimentos does not watch the
 * closed ones, nor Encerrados the wallet. */
export function walletActivity(
  activity: MarketDataActivity,
  ids?: number[],
  group: ActivityGroup = "open"
): MarketDataActivity {
  const own = ids ? new Set(ids) : null
  const running =
    activity.queue.running?.group === group ? activity.queue.running : null
  const groups = own
    ? (Object.fromEntries(
        Object.entries(activity.queue.groups).map(([name, counts]) => [
          name,
          {
            ...counts,
            queued: (counts.queued ?? []).filter((item) =>
              own.has(item.instrument_id)
            ),
          },
        ])
      ) as MarketDataActivity["queue"]["groups"])
    : activity.queue.groups
  return {
    queue: {
      ...activity.queue,
      groups,
      running,
      busy:
        running != null ||
        activity.queue.groups[group].waiting > 0 ||
        activity.queue.groups[group].quotes_pending,
      failures: own
        ? activity.queue.failures.filter((item) => own.has(item.instrument_id))
        : activity.queue.failures,
    },
    instruments: own
      ? activity.instruments.filter((item) => own.has(item.instrument_id))
      : activity.instruments,
  }
}

/** Failures the line reports: the queue's (a quote that could not be
 * fetched) and the syncs' (a code the sources do not know). */
export function activityFailures(
  activity: MarketDataActivity | null | undefined
): ActivityFailure[] {
  if (!activity) return []
  const seen = new Set<number>()
  const failures: ActivityFailure[] = []
  for (const item of activity.queue.failures) {
    seen.add(item.instrument_id)
    failures.push(item)
  }
  for (const item of activity.instruments) {
    if (item.status !== "error" || seen.has(item.instrument_id)) continue
    failures.push({
      instrument_id: item.instrument_id,
      ticker: item.ticker,
      message: item.last_error ?? "tente novamente",
    })
  }
  return failures
}

/** The step of one instrument's sync in words ("cotações oficiais · 2024"). */
export function runningStep(
  status: MarketDataStatus | undefined,
  kind: "quote" | "sync"
) {
  if (kind === "quote") return "cotação"
  if (!status) return "cotações"
  const progress =
    status.progress_total && status.progress_done != null
      ? `${status.progress_done + 1} de ${status.progress_total}`
      : null
  // A full sync has other steps (the trades' check, the notices), but
  // Investimentos only speaks of prices.
  switch (status.stage) {
    case "official_prices":
      return progress
        ? `cotações · ${status.stage_detail ? `${status.stage_detail} · ` : ""}${progress} ${status.progress_total === 1 ? "ano" : "anos"}`
        : "cotações"
    // The month being read already says how far it goes: no second count
    // beside the queue's ("cotas de 10/2026", not "cotas · 10/2026 · 9 de 10").
    case "fund_quotes":
      return status.stage_detail ? `cotas de ${status.stage_detail}` : "cotas"
    case "bond_prices":
      return "preços"
    default:
      return "cotações"
  }
}

const GROUP_LABELS: Record<ActivityGroup, string> = {
  open: "Em carteira",
  closed: "Encerrados",
}

/** The page's row of the queue: what the popover lists. */
export function activityRows(
  activity: MarketDataActivity,
  key: ActivityGroup = "open"
): ActivityRow[] {
  const { queue } = activity
  const byId = new Map(
    activity.instruments.map((item) => [item.instrument_id, item])
  )
  const rows: ActivityRow[] = []
  const label = GROUP_LABELS[key]
  const groupRow = (
    group: MarketDataActivity["queue"]["groups"]["open"]
  ): ActivityRow | null => {
    // The quote of the minute is not announced: only the full syncs of
    // the other sources (the official closes, CVM, the Treasury).
    const running =
      queue.running?.group === key && queue.running.kind === "sync"
        ? queue.running
        : null
    if (running) {
      const step = runningStep(byId.get(running.instrument_id), running.kind)
      return {
        key,
        label,
        detail: `${running.ticker} · ${step} · ${group.done + 1} de ${group.total}`,
        state: "running",
        name: running.ticker,
      }
    }
    if (group.waiting > 0)
      return {
        key,
        label,
        detail: `${group.waiting} na fila`,
        state: "waiting",
      }
    if (group.total > 0)
      return {
        key,
        label,
        detail:
          group.failed > 0
            ? `${group.done - group.failed} de ${group.total} atualizados`
            : `${group.total} ${group.total === 1 ? "atualizado" : "atualizados"}`,
        state: "done",
      }
    return null
  }
  const own = groupRow(queue.groups[key])
  // Syncs outside the queue (a sync asked for by a form) show as the page's
  // group: they take the place of its finished row, never a second one.
  const elsewhere = activity.instruments.filter(
    (item) =>
      syncing(item) && queue.running?.instrument_id !== item.instrument_id
  )
  if (own && own.state !== "done") rows.push(own)
  else if (elsewhere.length) {
    const first = elsewhere[0]
    rows.push({
      key,
      label,
      detail:
        first.status === "syncing"
          ? `${first.ticker} · ${runningStep(first, "sync")}`
          : `${elsewhere.length} na fila`,
      state: first.status === "syncing" ? "running" : "waiting",
      ...(first.status === "syncing" ? { name: first.ticker } : {}),
    })
  } else if (own) rows.push(own)
  return rows
}

export type ActivityStep = MarketDataActivity["queue"]["steps"][number]

/** The day's downloads while any is not over: every page shows them, since
 * every price waits for some. Empty once they all ended. */
export function preparingSteps(
  activity: MarketDataActivity | null | undefined
): ActivityStep[] {
  const steps = activity?.queue.steps ?? []
  return steps.some(
    (step) => step.state === "waiting" || step.state === "running"
  )
    ? steps
    : []
}

type AssetClass = MarketDataStatus["asset_class"]

/** The line names the kind of investment being updated, never the step. */
const CLASS_LABELS: Record<AssetClass, string> = {
  equity: "ações",
  fund: "fundos",
  government_bond: "Tesouro Direto",
  private_credit: "crédito privado",
  corporate_bond: "debêntures",
  securitized_credit: "CRI e CRA",
}

/** "Atualizando fundos": the class of what syncs now in the page's group
 * (or, between two, of the next one); "Atualizando" when unknown. */
function updatingText(activity: MarketDataActivity, group: ActivityGroup) {
  const { queue } = activity
  const running =
    queue.running?.group === group && queue.running.kind === "sync"
      ? queue.running.instrument_id
      : null
  const id =
    running ??
    activity.instruments.find((item) => item.status === "syncing")
      ?.instrument_id ??
    queue.groups[group].queued?.[0]?.instrument_id ??
    activity.instruments.find((item) => item.status === "pending")
      ?.instrument_id
  const item = activity.instruments.find((each) => each.instrument_id === id)
  return item ? `Atualizando ${CLASS_LABELS[item.asset_class]}` : "Atualizando"
}

/** How many waiting investments the popover names before "e mais N". */
export const QUEUED_SHOWN = 5

/** Who waits in the page's group, by name, in the order they will run:
 * the popover lists them under the group's row. */
export function queuedNames(
  activity: MarketDataActivity | null | undefined,
  group: ActivityGroup = "open"
): { names: string[]; more: number } {
  const queued = activity?.queue.groups[group].queued ?? []
  return {
    names: queued.slice(0, QUEUED_SHOWN).map((item) => item.ticker),
    more: Math.max(0, queued.length - QUEUED_SHOWN),
  }
}

/** When the page's group last ended: what is held is up to date before
 * what was sold finishes. */
export function groupCompletedAt(
  activity: MarketDataActivity | null | undefined,
  group: ActivityGroup = "open"
) {
  if (!activity) return null
  return (
    activity.queue.groups[group].completed_at ??
    activity.queue.last_completed_at ??
    null
  )
}

/** The line under the title: what runs now, the last failure, or when the
 * data was last updated. Null when there is nothing to say. */
export function activityText(
  activity: MarketDataActivity | null | undefined,
  now: Date,
  fallbackUpdatedAt?: string | null,
  group: ActivityGroup = "open"
): { text: string; tone: "muted" | "failed" } | null {
  if (!activity) {
    const when = activityTime(fallbackUpdatedAt, now)
    return when ? { text: `Última atualização ${when}`, tone: "muted" } : null
  }
  // Three states only: downloading, updating a kind of investment, or when
  // it last ended. The popover has the details.
  const rows = activityRows(activity, group)
  if (rows.some((row) => row.state === "running"))
    return { text: updatingText(activity, group), tone: "muted" }
  if (preparingSteps(activity).length)
    return { text: "Baixando dados", tone: "muted" }
  if (rows.some((row) => row.state === "waiting"))
    return { text: updatingText(activity, group), tone: "muted" }
  const failures = activityFailures(activity)
  if (failures.length === 1)
    return {
      text: `Falha ao atualizar ${failures[0].ticker} · ${failures[0].message}`,
      tone: "failed",
    }
  if (failures.length > 1)
    return {
      text: `Falha ao atualizar ${failures.length} investimentos`,
      tone: "failed",
    }
  const when = activityTime(
    groupCompletedAt(activity, group) ?? fallbackUpdatedAt,
    now
  )
  return when ? { text: `Última atualização ${when}`, tone: "muted" } : null
}
