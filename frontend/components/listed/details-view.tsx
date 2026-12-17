"use client"

import { MoneyText } from "@/components/shared/figure"
import { useCallback, useEffect, useRef, useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { useRouter } from "next/navigation"
import { Plus, RefreshCw } from "lucide-react"
import { PageHeader } from "@/components/shared/page-header"
import {
  MarketDataStatusLine,
  TradeCheckAlerts,
  useMarketDataPolling,
} from "@/components/investments/market-data-status"
import { focusTicker, InvestmentForm } from "@/components/listed/movement-form"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { TooltipProvider } from "@/components/ui/tooltip"
import type { ListedDetails, PortfolioOverview, Trade } from "@/lib/api"
import { type ClosedSort, walletQuery } from "@/lib/investments/context"
import {
  sumDecimals,
  type PositionSort,
} from "@/lib/investments/position-summary"
import {
  InvestmentHistoryCharts,
  isChartLimitation,
} from "@/components/investments/history-charts"
import { InvestmentEventDetails } from "@/components/investments/event-details"
import { InvestmentFinancialSummary } from "@/components/investments/financial-summary"
import { InvestmentTimeline } from "@/components/investments/timeline"
import {
  InvestmentSummarySkeleton,
  InvestmentChartSkeleton,
  InvestmentTimelineSkeleton,
} from "@/components/investments/loading"
import type { InvestmentEvent } from "@/lib/investments/history"
import { DistributionReceipt } from "@/components/investments/distribution-receipt"
import {
  DeleteMovementDialog,
  detailEndpoint,
  operationScope,
  scopeNames,
  useInvestmentCrumbs,
  useMovementDeletion,
} from "@/components/investments/instrument-details"
import {
  accountEvents,
  eventLabel,
  historyDate,
} from "@/lib/investments/history"
import { instrumentKind, instrumentUnit } from "@/lib/investments/terminology"
import { quantityFormat } from "@/lib/investments/format"
import { detailPath } from "@/lib/asset-routes"
import { apiErrorMessage } from "@/lib/api-error"
import { apiResult } from "@/lib/client"

export function ListedDetailsView({
  initial,
  overview,
  sort,
  closedSort,
}: {
  initial: ListedDetails
  overview: PortfolioOverview
  sort: PositionSort
  /** The order of the closed table it was opened from. */
  closedSort: ClosedSort
}) {
  const { investmentMoney } = useMoney()
  const router = useRouter()
  const [data, setData] = useState(initial)
  const [selectedEvents, setSelectedEvents] = useState<InvestmentEvent[]>([])
  const [receipt, setReceipt] = useState<InvestmentEvent | null>(null)
  const eventFocus = useRef<HTMLElement | SVGElement | null>(null)
  function openEvents(events: InvestmentEvent[]) {
    const active =
      document.getElementById(`event-actions-${events[0]?.id}`) ??
      document.activeElement
    eventFocus.current =
      active instanceof HTMLElement || active instanceof SVGElement
        ? active
        : null
    setSelectedEvents(events)
  }
  const [dialog, setDialog] = useState<
    "create" | Trade | { repeat: Trade } | null
  >(null)
  const [pending, setPending] = useState(false)
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  // Yahoo's history shows as soon as it arrives; the official data follows.
  // The skeletons only while that first history is on its way: a reload
  // after an action keeps the summary, the chart (its tab and indices) and
  // the timeline on screen, and only the refresh button shows it is busy.
  const firstHistory =
    !loadError &&
    ["pending", "syncing"].includes(data.history.sync_status) &&
    data.history.points.length === 0
  const registerRef = useRef<HTMLButtonElement>(null)
  const actionRefs = useRef(new Map<number, HTMLButtonElement>())
  const lastActionId = useRef<number | null>(null)
  const endpoint = detailEndpoint("listed", initial)
  const portfolios = overview.portfolios
  // One platform for every event in the dialog goes in its subtitle.
  const selectedAccounts = [
    ...new Set(
      selectedEvents.flatMap((item) =>
        item.investment_account_id ? [item.investment_account_id] : []
      )
    ),
  ]
  // Sold out in this scope: the investment sits under "Encerrados".
  const closed =
    data.trades.length > 0 &&
    (data.position == null || Number(data.position.quantity) === 0)
  const backHref = useInvestmentCrumbs({
    initial,
    name: data.ticker,
    closed,
    overview,
    sort,
    closedSort,
  })
  // A background reload (sync progress) keeps what is on screen: only an
  // action of the investor shows the skeleton.
  const reload = useCallback(
    async (quiet = false) => {
      if (!quiet) {
        setLoading(true)
        setLoadError(null)
      }
      try {
        const response = await apiResult<ListedDetails>(endpoint)
        if (response.status === 404) {
          setMissing(true)
          return
        }
        if (!response.ok) throw new Error()
        setData(response.body as ListedDetails)
        setMissing(false)
        setLoadError(null)
      } catch {
        // In the background, the next poll tries again; the data stays.
        if (!quiet)
          setLoadError(
            "Não foi possível atualizar a posição e o histórico. Tente novamente."
          )
      } finally {
        if (!quiet) setLoading(false)
      }
    },
    [endpoint]
  )
  const reloadQuietly = useCallback(() => reload(true), [reload])
  useEffect(() => {
    if (!["pending", "syncing"].includes(data.history.sync_status)) return
    const timer = window.setInterval(() => void reloadQuietly(), 3000)
    return () => window.clearInterval(timer)
  }, [data.history.sync_status, reloadQuietly])
  useMarketDataPolling(data.instrument_id, reloadQuietly)
  async function refreshHistory() {
    setLoading(true)
    setLoadError(null)
    try {
      const response = await apiResult(
        `/api/instruments/${data.instrument_id}/sync`,
        { method: "POST" }
      )
      if (!response.ok) throw new Error()
      await reload()
    } catch {
      setLoadError(
        "Não foi possível atualizar os preços e eventos. Os dados salvos continuam disponíveis."
      )
      setLoading(false)
    }
  }
  const { accountName, portfolioName } = scopeNames(overview)
  const multipleAccounts =
    new Set(data.components.map((item) => item.investment_account_id)).size > 1
  const currentPrice =
    data.position?.current_price ?? data.position?.last_close ?? null
  const multiplePortfolios =
    new Set(data.trades.map((item) => item.portfolio_id)).size > 1
  const { portfolioId, accountId } = operationScope(initial, data.trades)
  const componentQuantity = sumDecimals(
    data.components.map((item) => item.quantity)
  )
  const componentCost = sumDecimals(
    data.components.map((item) => item.acquisition_cost)
  )
  const otherLimitations = data.history.limitations.filter(
    (item) => !isChartLimitation(item)
  )
  const description =
    [
      instrumentKind(data.instrument_type),
      initial.portfolio_id ? portfolioName(initial.portfolio_id) : null,
      initial.investment_account_id
        ? accountName(initial.investment_account_id)
        : null,
    ]
      .filter(Boolean)
      .join(" · ") || undefined
  // Keep the last opened mode while the dialog plays its closing animation;
  // otherwise "Editar operação" flips to "Registrar operação" on cancel.
  const [shownDialog, setShownDialog] = useState<
    "create" | Trade | { repeat: Trade }
  >("create")
  if (dialog && dialog !== shownDialog) setShownDialog(dialog)
  const editing =
    shownDialog !== "create" && !("repeat" in shownDialog)
      ? shownDialog
      : undefined
  const repeating =
    shownDialog !== "create" && "repeat" in shownDialog
      ? shownDialog.repeat
      : undefined
  const finalFocus = () =>
    (lastActionId.current != null
      ? actionRefs.current.get(lastActionId.current)
      : null) ?? registerRef.current
  async function saved(trade: Trade) {
    setDialog(null)
    setMessage(null)
    const movedScope =
      (initial.portfolio_id != null &&
        trade.portfolio_id !== initial.portfolio_id) ||
      (initial.investment_account_id != null &&
        trade.investment_account_id !== initial.investment_account_id)
    if (trade.instrument_id !== data.instrument_id || movedScope) {
      const target = new URLSearchParams(
        walletQuery(initial.portfolio_id ? trade.portfolio_id : undefined, sort)
      )
      if (initial.investment_account_id)
        target.set("investment_account_id", String(trade.investment_account_id))
      router.replace(`${detailPath(trade.instrument_id)}?${target}`)
    } else {
      await reload()
      setMessage(editing ? "Operação atualizada." : "Operação registrada.")
    }
  }
  const deletion = useMovementDeletion<Trade>({
    url: (trade) => `/api/listed/movements/${trade.id}`,
    endpoint,
    backHref,
    reload,
    isEmpty: (body) => (body as ListedDetails).trades.length === 0,
    onDeleted: () => {
      lastActionId.current = null
      setMessage("Operação excluída.")
    },
  })
  const deleting = deletion.deleting
  const updating = pending || deletion.pending || loading || firstHistory
  return (
    <TooltipProvider>
      <div className="grid min-w-0 gap-8">
        <PageHeader
          title={data.ticker}
          description={description}
          actions={
            <>
              {/* Beside the action, not under the title: the header keeps two lines. */}
              <div className="mr-2">
                <MarketDataStatusLine
                  instrumentId={data.instrument_id}
                  initial={data.history.sync_status}
                />
              </div>
              <Button
                ref={registerRef}
                disabled={missing}
                onClick={() => {
                  setMessage(null)
                  lastActionId.current = null
                  setDialog("create")
                }}
              >
                <Plus />
                Registrar operação
              </Button>
            </>
          }
        />
        <TradeCheckAlerts
          instrumentId={data.instrument_id}
          onEdit={(tradeId) => {
            const target = data.trades.find((item) => item.id === tradeId)
            if (!target) return
            setMessage(null)
            lastActionId.current = target.id
            setDialog(target)
          }}
        />
        {/* Always there: a region added along with its text is not announced. */}
        <p role="status" className="sr-only">
          {message}
        </p>
        {missing ? (
          <p role="alert" className="text-sm text-muted-foreground">
            Este investimento não está mais disponível neste contexto. Volte à
            carteira para consultar a posição atual.
          </p>
        ) : (
          <>
            {firstHistory ? (
              <InvestmentSummarySkeleton />
            ) : (
              <InvestmentFinancialSummary data={data} />
            )}
            {firstHistory ? (
              <InvestmentChartSkeleton />
            ) : (
              <InvestmentHistoryCharts
                history={data.history}
                currency={data.currency}
                instrumentType={data.instrument_type}
                label={data.ticker}
              />
            )}
            {multipleAccounts || multiplePortfolios ? (
              <section
                className="grid min-w-0 gap-4"
                aria-labelledby="composition-title"
              >
                <h2 id="composition-title" className="text-lg font-medium">
                  Composição da posição
                </h2>
                <Table>
                  <TableCaption className="sr-only">
                    Posição por plataforma e portfólio
                  </TableCaption>
                  <TableHeader>
                    <TableRow>
                      <TableHead scope="col">Plataforma</TableHead>
                      {multiplePortfolios ? (
                        <TableHead scope="col">Portfólio</TableHead>
                      ) : null}
                      <TableHead
                        scope="col"
                        className="text-right tabular-nums"
                      >
                        Quantidade
                      </TableHead>
                      <TableHead
                        scope="col"
                        className="text-right tabular-nums"
                      >
                        Valor investido
                      </TableHead>
                      <TableHead
                        scope="col"
                        className="text-right tabular-nums"
                      >
                        Valor atual
                      </TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.components.map((item) => (
                      <TableRow
                        key={`${item.portfolio_id}:${item.investment_account_id}`}
                      >
                        <TableHead scope="row" className="h-auto py-2">
                          {accountName(item.investment_account_id)}
                        </TableHead>
                        {multiplePortfolios ? (
                          <TableCell>
                            {portfolioName(item.portfolio_id)}
                          </TableCell>
                        ) : null}
                        <TableCell className="text-right tabular-nums">
                          {quantityFormat.format(Number(item.quantity))}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          <MoneyText
                            text={investmentMoney(
                              item.acquisition_cost,
                              data.currency
                            )}
                          />
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          <MoneyText
                            text={
                              Number(item.quantity) === 0
                                ? investmentMoney(0, data.currency)
                                : currentPrice == null
                                  ? "Indisponível"
                                  : investmentMoney(
                                      Number(item.quantity) *
                                        Number(currentPrice),
                                      data.currency
                                    )
                            }
                          />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                  <TableFooter>
                    <TableRow>
                      <TableHead
                        scope="row"
                        colSpan={multiplePortfolios ? 2 : 1}
                        className="h-auto py-2"
                      >
                        Total
                      </TableHead>
                      <TableCell className="text-right tabular-nums">
                        {quantityFormat.format(Number(componentQuantity))}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        <MoneyText
                          text={investmentMoney(componentCost, data.currency)}
                        />
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        <MoneyText
                          text={
                            Number(componentQuantity) === 0
                              ? investmentMoney(0, data.currency)
                              : currentPrice == null
                                ? "Indisponível"
                                : investmentMoney(
                                    Number(componentQuantity) *
                                      Number(currentPrice),
                                    data.currency
                                  )
                          }
                        />
                      </TableCell>
                    </TableRow>
                  </TableFooter>
                </Table>
              </section>
            ) : null}
            <section
              className="grid min-w-0 gap-4"
              aria-labelledby="history-title"
              aria-busy={updating}
            >
              <div className="flex items-center justify-between gap-4">
                <h2 id="history-title" className="text-lg font-medium">
                  Histórico do investimento
                </h2>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Atualizar histórico"
                  disabled={updating}
                  onClick={() => void refreshHistory()}
                >
                  <RefreshCw
                    className={
                      updating ? "animate-spin motion-reduce:animate-none" : ""
                    }
                  />
                </Button>
              </div>
              {loadError ? (
                <p role="alert" className="text-sm text-destructive">
                  {loadError}
                </p>
              ) : null}
              {firstHistory ? (
                <InvestmentTimelineSkeleton
                  rows={Math.max(accountEvents(data.history.events).length, 1)}
                />
              ) : accountEvents(data.history.events).length ? (
                <InvestmentTimeline
                  events={accountEvents(data.history.events)}
                  trades={data.trades}
                  currency={data.currency}
                  instrumentType={data.instrument_type}
                  ticker={data.ticker}
                  accountName={accountName}
                  onSelect={openEvents}
                  onEditReceipt={setReceipt}
                  onRestore={async (event) => {
                    setLoadError(null)
                    setMessage(null)
                    try {
                      const response = await apiResult(
                        `/api/corporate-actions/${event.action_id}/receipts`,
                        {
                          method: "POST",
                          body: {
                            portfolio_id: event.portfolio_id,
                            investment_account_id: event.investment_account_id,
                            credited_date: event.received_date,
                            version: event.receipt_version,
                            restore_automatic: true,
                          },
                        }
                      )
                      if (!response.ok) {
                        setLoadError(
                          apiErrorMessage(
                            response.body,
                            "Não foi possível restaurar o cálculo automático."
                          )
                        )
                        return
                      }
                      await reload()
                      setMessage("Cálculo automático restaurado.")
                    } catch {
                      setLoadError(
                        "Não foi possível restaurar o cálculo automático. Tente novamente."
                      )
                    }
                  }}
                  onEdit={(trade) => {
                    setMessage(null)
                    lastActionId.current = trade.id
                    setDialog(trade)
                  }}
                  onRepeat={(trade) => {
                    setMessage(null)
                    lastActionId.current = trade.id
                    setDialog({ repeat: trade })
                  }}
                  onDelete={(trade) => {
                    setMessage(null)
                    lastActionId.current = trade.id
                    deletion.ask(trade)
                  }}
                  registerAction={(id, node) => {
                    if (node) actionRefs.current.set(id, node)
                    else actionRefs.current.delete(id)
                  }}
                />
              ) : (
                <p className="text-sm text-muted-foreground">
                  Nenhuma operação ativa neste contexto. Registre uma operação
                  para compor a posição.
                </p>
              )}
            </section>
            <details className="text-sm text-muted-foreground">
              <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
                Sobre os dados
              </summary>
              <ul className="mt-3 grid gap-2">
                <li>
                  Preços sem ajuste por proventos; eventos de quantidade usam a
                  unidade atual. As operações preservam seus preços reais.
                </li>
                <li>
                  A diferença entre o valor da posição e o valor investido
                  representa a valorização não realizada. Vendas reduzem a
                  posição; proventos são um fluxo separado.
                </li>
                {otherLimitations.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </details>
          </>
        )}
        {receipt ? (
          <DistributionReceipt
            key={`${receipt.id}:${receipt.receipt_version}`}
            event={receipt}
            instrumentType={data.instrument_type}
            open
            onOpenChange={(open) => {
              if (!open) setReceipt(null)
            }}
            subtitle={`${data.ticker} · ${accountName(receipt.investment_account_id!)} · ${quantityFormat.format(Number(receipt.eligible_quantity))} ${instrumentUnit(data.instrument_type, Number(receipt.eligible_quantity) !== 1)}`}
            currency={data.currency}
            accounts={overview.accounts
              .filter(
                (account) =>
                  account.default_currency ===
                  (receipt.currency ?? data.currency)
              )
              .map((account) => ({
                id: account.id,
                name: accountName(account.id),
              }))}
            onComplete={async () => {
              setMessage(null)
              await reload()
              setMessage("Recebimento atualizado.")
            }}
          />
        ) : null}
        <Dialog
          open={selectedEvents.length > 0}
          onOpenChange={(open) => {
            if (!open) setSelectedEvents([])
          }}
        >
          <DialogContent
            className="max-h-[90vh] overflow-y-auto"
            finalFocus={() => {
              if (!dialog && !deleting) {
                const action = document.getElementById(
                  `event-actions-${selectedEvents[0]?.id}`
                )
                if (eventFocus.current?.isConnected) eventFocus.current.focus()
                else action?.focus()
              }
              return false
            }}
          >
            <DialogHeader>
              <DialogTitle>
                {selectedEvents.length === 1
                  ? eventLabel(selectedEvents[0])
                  : "Eventos do investimento"}
              </DialogTitle>
              <DialogDescription>
                {[
                  data.ticker,
                  selectedAccounts.length === 1
                    ? accountName(selectedAccounts[0])
                    : null,
                  selectedEvents[0]?.date
                    ? `${selectedEvents[0].status ? "Data-ex " : ""}${historyDate(selectedEvents[0].ex_date ?? selectedEvents[0].date)}`
                    : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </DialogDescription>
            </DialogHeader>
            <div className="grid gap-6">
              {selectedEvents.map((selected) => {
                const event =
                  data.history.events.find((e) => e.id === selected.id) ??
                  selected
                const trade = data.trades.find((t) => t.id === event.trade_id)
                return (
                  <div key={event.id} className="grid gap-4">
                    {selectedEvents.length > 1 ? (
                      <h3 className="text-sm font-medium">
                        {eventLabel(event)}
                      </h3>
                    ) : null}
                    <InvestmentEventDetails
                      event={event}
                      accountName={accountName}
                      portfolioName={
                        portfolios.length > 1 ? portfolioName : undefined
                      }
                      showAccount={selectedAccounts.length > 1}
                      currency={data.currency}
                      instrumentType={data.instrument_type}
                      adjustments={data.history.events.filter(
                        (item) =>
                          item.action_id != null &&
                          !item.status &&
                          event.adjustment_action_ids?.includes(item.action_id)
                      )}
                    />
                    {trade ? (
                      <div className="flex flex-wrap gap-2">
                        <Button
                          variant="outline"
                          onClick={() => {
                            setSelectedEvents([])
                            lastActionId.current = trade.id
                            setDialog(trade)
                          }}
                        >
                          Editar operação
                        </Button>
                        <Button
                          variant="ghost"
                          onClick={() => {
                            setSelectedEvents([])
                            lastActionId.current = trade.id
                            deletion.ask(trade)
                          }}
                        >
                          Excluir operação
                        </Button>
                      </div>
                    ) : null}
                  </div>
                )
              })}
            </div>
          </DialogContent>
        </Dialog>
        <Dialog
          open={dialog !== null}
          onOpenChange={(open) => {
            if (!open && !pending) setDialog(null)
          }}
        >
          <DialogContent
            className="max-h-[90vh] overflow-y-auto sm:max-w-3xl"
            initialFocus={focusTicker}
            finalFocus={finalFocus}
          >
            <InvestmentForm
              key={
                editing
                  ? `edit:${editing.id}`
                  : repeating
                    ? `repeat:${repeating.id}`
                    : "create"
              }
              initialOverview={overview}
              initialTicker={data.ticker}
              initialPortfolioId={portfolioId}
              initialAccountId={accountId}
              trade={editing}
              repeatTrade={repeating}
              onCancel={() => setDialog(null)}
              onPendingChange={setPending}
              onComplete={saved}
            />
          </DialogContent>
        </Dialog>
        <DeleteMovementDialog
          deletion={deletion}
          title={`Excluir esta ${deleting?.operation_type === "sell" ? "venda" : "compra"}?`}
          description={
            deleting
              ? `A ${deleting.operation_type === "sell" ? "venda" : "compra"} de ${quantityFormat.format(Number(deleting.quantity))} ${instrumentUnit(data.instrument_type, Number(deleting.quantity) !== 1)} de ${deleting.ticker} em ${historyDate(deleting.trade_date)} na plataforma ${accountName(deleting.investment_account_id)}, no valor de ${investmentMoney(deleting.total_disbursement, data.currency)}, será excluída. A posição e os valores da carteira serão recalculados.`
              : ""
          }
          confirm="Excluir operação"
          finalFocus={finalFocus}
        />
      </div>
    </TooltipProvider>
  )
}
