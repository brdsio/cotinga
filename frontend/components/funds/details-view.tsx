"use client"

import { useCallback, useEffect, useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { useRouter } from "next/navigation"
import { Plus, RefreshCw } from "lucide-react"
import { PageHeader } from "@/components/shared/page-header"
import { FundTaxRegimeSelect } from "@/components/funds/tax-regime-select"
import {
  MarketDataStatusLine,
  useMarketDataPolling,
} from "@/components/investments/market-data-status"
import {
  FundMovementForm,
  focusFund,
  type PlanChoice,
} from "@/components/funds/movement-form"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent } from "@/components/ui/dialog"
import { TooltipProvider } from "@/components/ui/tooltip"
import { InvestmentHistoryCharts } from "@/components/investments/history-charts"
import {
  InvestmentChartSkeleton,
  InvestmentTimelineSkeleton,
} from "@/components/investments/loading"
import {
  DeleteMovementDialog,
  detailEndpoint,
  operationScope,
  scopeNames,
  useInvestmentCrumbs,
  useMovementDeletion,
  useOperationFocus,
} from "@/components/investments/instrument-details"
import type {
  FundDetails,
  FundLot,
  FundMovement,
  PortfolioOverview,
} from "@/lib/api"
import { movementLabel, planLabels } from "@/lib/funds/format"
import { type ClosedSort, walletQuery } from "@/lib/investments/context"
import { historyDate } from "@/lib/investments/history"
import { detailPath } from "@/lib/asset-routes"
import {
  sumDecimals,
  type PositionSort,
} from "@/lib/investments/position-summary"
import { notifyMovementsChanged } from "@/lib/investments/movements-events"
import { cn } from "@/lib/utils"
import { apiResult } from "@/lib/client"
import { FundSummary } from "@/components/funds/summary"
import { LotsTable } from "@/components/funds/lots-table"
import { FundTimeline } from "@/components/funds/timeline"

export function FundDetailsView({
  initial,
  overview,
  sort,
  closedSort,
}: {
  initial: FundDetails
  overview: PortfolioOverview
  sort: PositionSort
  closedSort: ClosedSort
}) {
  const { investmentMoney } = useMoney()
  const router = useRouter()
  const [data, setData] = useState(initial)
  const [dialog, setDialog] = useState<"create" | FundMovement | null>(null)
  const [shown, setShown] = useState<"create" | FundMovement>("create")
  if (dialog && dialog !== shown) setShown(dialog)
  const [pending, setPending] = useState(false)
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [regimeError, setRegimeError] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  const { registerRef, openedFrom, finalFocus } = useOperationFocus()
  const pension = data.product === "pension"
  const endpoint = detailEndpoint("funds", initial)
  const closed = data.movements.length > 0 && data.position == null
  // The skeleton only while the first prices are on their way: a reload after
  // an action keeps the chart (its tab and indices) and the timeline on
  // screen, and only the refresh button shows it is busy.
  const firstPrices =
    ["pending", "syncing"].includes(data.history.sync_status) &&
    data.history.points.every((point) => point.price == null)
  const updating = loading || firstPrices
  const backHref = useInvestmentCrumbs({
    initial,
    name: data.name,
    closed,
    overview,
    sort,
    closedSort,
  })
  const reload = useCallback(
    async (quiet = false) => {
      if (!quiet) {
        setLoading(true)
        setLoadError(null)
      }
      try {
        const response = await apiResult<FundDetails>(endpoint)
        if (response.status === 404) {
          setMissing(true)
          return
        }
        if (!response.ok) throw new Error()
        setData(response.body as FundDetails)
        setMissing(false)
      } catch {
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
  async function refreshQuotes() {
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
        "Não foi possível atualizar as cotas. Os dados salvos continuam disponíveis."
      )
      setLoading(false)
    }
  }
  const { accountName, portfolioName } = scopeNames(overview)
  const multipleAccounts =
    new Set(data.lots.map((lot) => lot.investment_account_id)).size > 1
  const lastContribution = data.movements.find(
    (item) => item.movement_type === "subscription"
  )
  // Where the quotas are: a redemption (and a pension contribution) goes
  // to one of them. Each with what it holds on the last quota, so the form
  // need not ask the server.
  const held = new Map<string, { choice: PlanChoice; lots: FundLot[] }>()
  for (const lot of data.lots) {
    if (!(Number(lot.quantity) > 0)) continue
    const plan = pension ? (lot.pension_plan as "PGBL" | "VGBL" | null) : null
    const regime = pension ? lot.tax_regime : null
    const key = [
      lot.portfolio_id,
      lot.investment_account_id,
      plan,
      regime,
    ].join(":")
    const entry = held.get(key) ?? {
      choice: {
        portfolioId: lot.portfolio_id,
        accountId: lot.investment_account_id,
        plan,
        regime,
      },
      lots: [],
    }
    entry.lots.push(lot)
    held.set(key, entry)
  }
  const plans = [...held.values()]
    .map(({ choice, lots }): PlanChoice => ({
      ...choice,
      held: {
        quantity: sumDecimals(lots.map((lot) => lot.quantity)),
        value: lots.every((lot) => lot.market_value != null)
          ? sumDecimals(lots.map((lot) => lot.market_value as string))
          : null,
      },
    }))
    .filter((item) => !pension || item.plan)
  const lastQuota =
    data.summary.quote_date && data.summary.quota
      ? { date: data.summary.quote_date, quota: data.summary.quota }
      : undefined
  const { portfolioId, accountId } = operationScope(initial, data.movements)
  const planNames = planLabels(data)
  // "Previdência · PGBL · Regressiva", "Fundo de Investimento · Ações".
  const description =
    [
      data.product === "pension" ? "Previdência" : "Fundo de Investimento",
      data.product === "pension"
        ? planNames.join(", ") || null
        : data.classification,
      initial.portfolio_id ? portfolioName(initial.portfolio_id) : null,
      initial.investment_account_id
        ? accountName(initial.investment_account_id)
        : null,
    ]
      .filter(Boolean)
      .join(" · ") || undefined
  const editing = shown !== "create" ? shown : undefined
  async function saved(movement: FundMovement) {
    setDialog(null)
    setMessage(null)
    if (movement.instrument_id !== data.instrument_id)
      router.replace(
        `${detailPath(movement.instrument_id)}?${walletQuery(initial.portfolio_id ?? undefined, sort)}`
      )
    else {
      await reload()
      setMessage(
        editing ? "Movimentação atualizada." : "Movimentação registrada."
      )
    }
  }
  const deletion = useMovementDeletion<FundMovement>({
    url: (movement) => `/api/funds/movements/${movement.id}`,
    endpoint,
    backHref,
    reload,
    isEmpty: (body) => (body as FundDetails).movements.length === 0,
    onDeleted: () => {
      openedFrom(null)
      setMessage("Movimentação excluída.")
    },
    failure: "Não foi possível excluir esta movimentação. Tente novamente.",
  })
  const deleting = deletion.deleting
  const lotsTitle = pension ? "Aportes" : "Aplicações"
  const deletingLabel = deleting
    ? movementLabel(deleting.movement_type, data.product).toLocaleLowerCase(
        "pt-BR"
      )
    : ""
  // "a aplicação", "o aporte", "o resgate".
  const feminine = deletingLabel === "aplicação"
  return (
    <TooltipProvider>
      <div className="grid min-w-0 gap-8">
        <PageHeader
          title={data.name}
          description={description}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <div className="mr-2">
                <MarketDataStatusLine
                  instrumentId={data.instrument_id}
                  initial={data.history.sync_status}
                  fund
                />
              </div>
              {data.tax_regime && !missing ? (
                <FundTaxRegimeSelect
                  instrumentId={data.instrument_id}
                  value={data.tax_regime}
                  registry={data.registry_tax_regime}
                  onError={setRegimeError}
                  onSaved={async () => {
                    setMessage(null)
                    notifyMovementsChanged()
                    await reload()
                    setMessage("Tabela do imposto atualizada.")
                  }}
                />
              ) : null}
              <Button
                ref={registerRef}
                disabled={missing}
                onClick={() => {
                  setMessage(null)
                  openedFrom(null)
                  setDialog("create")
                }}
              >
                <Plus />
                Registrar movimentação
              </Button>
            </div>
          }
        />
        {/* Always there: a region added along with its text is not announced. */}
        <p role="status" className="sr-only">
          {message}
        </p>
        {regimeError ? (
          <p role="alert" className="text-sm text-destructive">
            {regimeError}
          </p>
        ) : null}
        {missing ? (
          <p role="alert" className="text-sm text-muted-foreground">
            Este investimento não está mais disponível neste contexto. Volte à
            carteira para consultar a posição atual.
          </p>
        ) : (
          <>
            <FundSummary data={data} />
            {firstPrices ? (
              <InvestmentChartSkeleton />
            ) : (
              <InvestmentHistoryCharts
                history={data.history}
                currency="BRL"
                instrumentType={pension ? "PENSION_FUND" : "FUND"}
                classification={data.classification}
                label="Fundo"
              />
            )}
            {data.lots.length > 0 ? (
              <section
                className="grid min-w-0 gap-4"
                aria-labelledby="lots-title"
              >
                <h2 id="lots-title" className="text-lg font-medium">
                  {lotsTitle}
                </h2>
                <LotsTable
                  data={data}
                  accountName={accountName}
                  multipleAccounts={multipleAccounts}
                />
                {data.summary.quote_date ? (
                  <p className="text-sm text-muted-foreground">
                    Imposto estimado como se cada{" "}
                    {pension
                      ? "aporte fosse resgatado"
                      : "aplicação fosse resgatada"}{" "}
                    com a cota de {historyDate(data.summary.quote_date)}, na
                    tabela escolhida
                    {data.come_cotas
                      ? ", descontado o come-cotas já retido"
                      : ""}
                    .
                  </p>
                ) : null}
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
                  aria-label="Atualizar cotas"
                  disabled={loading}
                  onClick={() => void refreshQuotes()}
                >
                  <RefreshCw
                    className={cn(
                      loading && "animate-spin motion-reduce:animate-none"
                    )}
                  />
                </Button>
              </div>
              {loadError ? (
                <p role="alert" className="text-sm text-destructive">
                  {loadError}
                </p>
              ) : null}
              {firstPrices ? (
                <InvestmentTimelineSkeleton
                  rows={Math.max(data.history.events.length, 1)}
                />
              ) : (
                <FundTimeline
                  data={data}
                  accountName={accountName}
                  onEdit={(movement) => {
                    setMessage(null)
                    openedFrom(movement.id)
                    setDialog(movement)
                  }}
                  onDelete={(movement) => {
                    setMessage(null)
                    openedFrom(movement.id)
                    deletion.ask(movement)
                  }}
                />
              )}
            </section>
            <details className="text-sm text-muted-foreground">
              <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
                Sobre o cálculo
              </summary>
              <ul className="mt-3 grid gap-2">
                <li>
                  Cotas diárias do informe diário da CVM. Cada{" "}
                  {pension ? "aporte" : "aplicação"} guarda a cota, a data e a
                  tabela do imposto; o resgate sai das mais antigas primeiro, na
                  mesma plataforma
                  {pension
                    ? " e no mesmo plano (PGBL ou VGBL e a mesma tabela)"
                    : ""}
                  .
                </li>
                {pension ? (
                  <>
                    <li>
                      Tabela regressiva: 35% até 2 anos de cada aporte, caindo 5
                      pontos a cada 2 anos até 10% depois de 10 anos.
                      Progressiva: 15% retido no resgate, ajustado na declaração
                      anual.
                    </li>
                    <li>
                      No PGBL o imposto incide sobre todo o valor resgatado; no
                      VGBL, só sobre o rendimento. Previdência não tem
                      come-cotas.
                    </li>
                  </>
                ) : (
                  <>
                    <li>
                      Come-cotas: no último dia útil de maio e de novembro, o
                      fundo aberto retém 15% (longo prazo) ou 20% (curto prazo)
                      do rendimento desde a aplicação ou o come-cotas anterior,
                      em cotas. Fundos de ações não têm come-cotas.
                    </li>
                    <li>
                      No resgate, a alíquota da tabela pelo prazo da aplicação
                      sobre o rendimento, menos o come-cotas já retido. IOF nos
                      primeiros 29 dias, de 96% a 3% do rendimento.
                    </li>
                  </>
                )}
                <li>
                  O extrato da plataforma pode arredondar cotas e impostos de
                  outro jeito; os valores aqui são estimativas.
                </li>
                {data.limitations.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </details>
          </>
        )}
        <Dialog
          open={dialog !== null}
          onOpenChange={(open) => {
            if (!open && !pending) setDialog(null)
          }}
        >
          <DialogContent
            className="max-h-[90vh] overflow-y-auto sm:max-w-3xl"
            initialFocus={focusFund}
            finalFocus={finalFocus}
          >
            <FundMovementForm
              key={editing ? `edit:${editing.id}` : "create"}
              product={data.product}
              initialOverview={overview}
              initialPortfolioId={portfolioId}
              initialAccountId={accountId}
              initialFund={{
                key: data.key,
                name: data.name,
                cnpj: data.cnpj,
                come_cotas: data.come_cotas,
                classification: data.classification,
                status: data.status,
                fund_type: data.fund_type,
                active: data.status === "Em Funcionamento Normal",
              }}
              initialPlan={lastContribution?.pension_plan}
              initialRegime={
                data.product === "pension"
                  ? lastContribution?.tax_regime
                  : undefined
              }
              plans={plans}
              lastQuota={lastQuota}
              movement={editing}
              onCancel={() => setDialog(null)}
              onPendingChange={setPending}
              onComplete={saved}
            />
          </DialogContent>
        </Dialog>
        <DeleteMovementDialog
          deletion={deletion}
          title={`Excluir ${feminine ? "esta" : "este"} ${deletingLabel}?`}
          description={
            deleting
              ? `${feminine ? "A" : "O"} ${deletingLabel} de ${historyDate(deleting.movement_date)} na plataforma ${accountName(deleting.investment_account_id)}, no valor de ${investmentMoney(deleting.amount, "BRL")}, será ${feminine ? "excluída" : "excluído"}. A posição, o come-cotas e o imposto estimado serão recalculados.`
              : ""
          }
          confirm="Excluir movimentação"
          finalFocus={finalFocus}
        />
      </div>
    </TooltipProvider>
  )
}
