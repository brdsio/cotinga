"use client"

import { useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { MoreHorizontal } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import type { Trade } from "@/lib/api"
import { distinctNames, operationActions } from "@/lib/investments/action-names"
import { quantityFormat } from "@/lib/investments/format"
import { instrumentUnit } from "@/lib/investments/terminology"
import { InvestmentEventSymbol } from "@/components/investments/event-marker"
import { cn } from "@/lib/utils"
import {
  distributionStates,
  distributionDates,
  distributionYield,
  eventLabel,
  historyDate,
  type InvestmentEvent,
  unitsChanged,
  closedCycleDays,
} from "@/lib/investments/history"

export function filterInvestmentEvents(
  events: InvestmentEvent[],
  filter: string
) {
  return events.filter(
    (event) =>
      filter === "all" ||
      (filter === "trades" ? !!event.trade_id : !!event.status)
  )
}

/**
 * Where each closed cycle starts in a newest-first list: the gap goes above
 * the sale that zeroed the position and above the distributions it earned,
 * those that went ex up to the day of that sale (sold on the ex-date, the
 * position still held the data-com).
 */
export function closedCycleStarts(events: InvestmentEvent[]) {
  const starts = new Set<number>()
  events.forEach((event, index) => {
    if (!event.position_closed || !event.date) return
    let start = index
    while (start > 0) {
      const above = events[start - 1]
      const ex = above.ex_date ?? above.date
      if (!above.status || !ex || ex > event.date) break
      start -= 1
    }
    if (start > 0) starts.add(start)
  })
  return starts
}

/** How each event reads after "Ações", with its article. */
const eventArticles: Record<string, string> = {
  buy: "da compra",
  sell: "da venda",
  cash_distribution: "do provento",
  dividend: "do dividendo",
  jcp: "do JCP",
  income: "do rendimento",
  split: "do desdobramento",
  reverse_split: "do grupamento",
  stock_bonus: "da bonificação",
}

export function InvestmentTimeline({
  events,
  trades,
  currency,
  accountName,
  onSelect,
  onEdit,
  onRepeat,
  onDelete,
  registerAction,
  onEditReceipt,
  onRestore,
  instrumentType,
  ticker,
}: {
  events: InvestmentEvent[]
  trades: Trade[]
  currency: string
  accountName: (id: number) => string
  onSelect: (events: InvestmentEvent[]) => void
  onRepeat: (trade: Trade) => void
  onEdit: (trade: Trade) => void
  onDelete: (trade: Trade) => void
  registerAction: (id: number, node: HTMLButtonElement | null) => void
  onEditReceipt?: (event: InvestmentEvent) => void
  onRestore?: (event: InvestmentEvent) => void
  instrumentType?: string | null
  /** Names the investment in each row's menu. */
  ticker?: string
}) {
  const { investmentMoney } = useMoney()
  const [filter, setFilter] = useState("all")
  const filters =
    events.length >= 8 &&
    events.some((e) => e.trade_id) &&
    events.some((e) => e.status)
  const visible = filterInvestmentEvents(events, filters ? filter : "all")
  const cycleStarts = closedCycleStarts(visible)
  // From all events: a filter must not change how long a cycle lasted.
  const heldDays = closedCycleDays(events)
  // From all events too: a filter must not renumber identical operations.
  const actionNames = distinctNames(
    events.map((event) => {
      const trade = trades.find((t) => t.id === event.trade_id)
      const asset = trade?.ticker ?? ticker
      const quantity =
        trade && (event.adjusted_quantity ?? trade.quantity ?? null)
      const units =
        quantity == null
          ? asset
          : `${quantityFormat.format(Number(quantity))} ${asset ?? instrumentUnit(instrumentType, Number(quantity) !== 1)}`
      const what = trade?.short_sale
        ? "da venda a descoberto"
        : (eventArticles[event.type] ?? `de ${eventLabel(event)}`)
      return {
        key: event.id,
        name: operationActions({
          what: units ? `${what} de ${units}` : what,
          date: historyDate(event.history_date ?? event.date),
          account: event.investment_account_id
            ? accountName(event.investment_account_id)
            : null,
        }),
      }
    })
  )
  const list = (
    <ul className="divide-y">
      {visible.map((event, index) => {
        const trade = trades.find((t) => t.id === event.trade_id)
        const amount =
          trade?.total_disbursement ?? event.net_amount ?? event.gross_amount
        const units = (value: string) =>
          `${quantityFormat.format(Number(value))} ${instrumentUnit(instrumentType, Number(value) !== 1)}`
        const unitMoney = (value: string) =>
          investmentMoney(value, event.currency ?? currency, true)
        // Lines read in today's units, like the chart; the record's own
        // units, as on the note or statement, go in the secondary line.
        const shownAmount =
          event.adjusted_amount_per_share ?? event.amount_per_share
        const shownEligible = event.adjusted_quantity ?? event.eligible_quantity
        const label = trade
          ? `${trade.operation_type === "sell" ? (trade.short_sale ? "Venda a descoberto" : "Venda") : "Compra"} de ${units(event.adjusted_quantity ?? trade.quantity)} a ${unitMoney(event.adjusted_unit_price ?? trade.unit_price)}`
          : `${eventLabel(event)}${event.ratio_numerator && event.ratio_denominator ? ` de ${quantityFormat.format(Number(event.ratio_denominator))} para ${quantityFormat.format(Number(event.ratio_numerator))}` : ""}${shownAmount ? ` de ${unitMoney(shownAmount)} por ${instrumentUnit(instrumentType)}` : ""}${shownEligible ? ` · ${units(shownEligible)}` : ""}${distributionYield(event) ? ` · yield de ${distributionYield(event)}` : ""}`
        // A distribution's own units are in its details.
        const original =
          trade && unitsChanged(event)
            ? `Na operação: ${units(trade.quantity)} a ${unitMoney(trade.unit_price)}`
            : null
        return (
          <li
            key={event.id}
            data-movement-id={trade?.id}
            className={cn(
              "flex min-w-0 items-center gap-2",
              // Separa o ciclo encerrado de uma posição reaberta acima.
              cycleStarts.has(index) && "mt-6"
            )}
          >
            <svg
              viewBox="-12 -12 24 24"
              className="size-5 shrink-0"
              aria-hidden="true"
            >
              <InvestmentEventSymbol
                type={
                  trade
                    ? trade.operation_type
                    : event.status
                      ? "distribution"
                      : "corporate"
                }
              />
            </svg>
            <div className="grid min-w-0 flex-1 gap-1 py-3 text-sm">
              <span className="min-w-0 font-medium">{label}</span>
              {event.status &&
              event.withholding != null &&
              event.note?.trim() ? (
                <span className="break-words whitespace-pre-wrap text-muted-foreground">
                  {event.note}
                </span>
              ) : null}
              {event.tax_warning ? (
                <span className="text-muted-foreground">
                  Confira se o IR foi de 15% ou 17,5%
                </span>
              ) : null}
              <span className="text-muted-foreground">
                {/* A distribution keeps its dates only: the platform, the
                    record's own units and the rest are in its details. */}
                {event.status
                  ? distributionDates(event)
                  : `${historyDate(event.history_date ?? event.date)} · ${
                      event.investment_account_id
                        ? accountName(event.investment_account_id)
                        : event.type === "distribution_gap"
                          ? event.quantity_gap
                            ? "Nenhuma fonte trouxe a proporção"
                            : "Nenhuma fonte trouxe o valor"
                          : "Evento societário"
                    }`}
                {original ? ` · ${original}` : ""}
                {event.status &&
                event.status !== "received" &&
                // "a receber em …" already says it.
                event.status !== "receivable"
                  ? ` · ${distributionStates[event.status]}`
                  : ""}
                {event.day_trade ? " · Day trade" : ""}
                {event.position_closed
                  ? ` · Posição zerada${heldDays.has(event.id) ? ` após ${quantityFormat.format(heldDays.get(event.id)!)} ${heldDays.get(event.id) === 1 ? "dia" : "dias"}` : ""}`
                  : ""}
                {trade && trade.market === "B3" && trade.market_check === null
                  ? " · Verificando na B3"
                  : trade?.market_check === "failed"
                    ? " · Conferir na B3"
                    : ""}
              </span>
            </div>
            <span className="shrink-0 text-right text-sm font-medium tabular-nums">
              {amount != null ? (
                investmentMoney(amount, event.currency ?? currency)
              ) : trade || event.status ? (
                "Indisponível"
              ) : (
                <span className="sr-only">Sem movimentação financeira</span>
              )}
              {event.status && event.net_amount == null && amount != null ? (
                <span className="block font-normal text-muted-foreground">
                  Bruto atribuído
                </span>
              ) : null}
            </span>
            <DropdownMenu>
              <DropdownMenuTrigger
                render={
                  <Button
                    id={`event-actions-${event.id}`}
                    variant="ghost"
                    size="icon"
                    aria-label={actionNames.get(event.id)}
                    ref={(node) => {
                      if (trade) registerAction(trade.id, node)
                    }}
                  >
                    <MoreHorizontal />
                  </Button>
                }
              />
              <DropdownMenuContent
                align="end"
                className="w-max min-w-48 [&_[role=menuitem]]:whitespace-nowrap"
              >
                {trade ? (
                  <>
                    <DropdownMenuItem onClick={() => onEdit(trade)}>
                      Editar operação
                    </DropdownMenuItem>
                    <DropdownMenuItem onClick={() => onRepeat(trade)}>
                      Repetir operação
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      variant="destructive"
                      onClick={() => onDelete(trade)}
                    >
                      Excluir operação
                    </DropdownMenuItem>
                  </>
                ) : (
                  <>
                    {event.status &&
                    Number(event.eligible_quantity ?? 0) > 0 ? (
                      <DropdownMenuItem onClick={() => onEditReceipt?.(event)}>
                        Editar recebimento
                      </DropdownMenuItem>
                    ) : null}
                    <DropdownMenuItem onClick={() => onSelect([event])}>
                      Consultar origem
                    </DropdownMenuItem>
                    {event.manual_override ? (
                      <DropdownMenuItem onClick={() => onRestore?.(event)}>
                        Restaurar cálculo automático
                      </DropdownMenuItem>
                    ) : null}
                  </>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          </li>
        )
      })}
    </ul>
  )
  if (!filters) return list
  return (
    <Tabs value={filter} onValueChange={(value) => setFilter(String(value))}>
      <TabsList variant="line" aria-label="Filtrar histórico">
        <TabsTrigger value="all">Todos</TabsTrigger>
        <TabsTrigger value="trades">Operações</TabsTrigger>
        <TabsTrigger value="distributions">Proventos</TabsTrigger>
      </TabsList>
      <TabsContent value={filter} className="mt-2">
        <p className="sr-only" aria-live="polite">
          Mostrando {visible.length} de {events.length} eventos
        </p>
        {list}
      </TabsContent>
    </Tabs>
  )
}
