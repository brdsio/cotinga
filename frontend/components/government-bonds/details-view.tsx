"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { useRouter } from "next/navigation"
import { AlertTriangle, Plus, RefreshCw } from "lucide-react"
import { PageHeader } from "@/components/shared/page-header"
import {
  MarketDataStatusLine,
  useMarketDataPolling,
} from "@/components/investments/market-data-status"
import {
  BondMovementForm,
  focusBond,
  type Holding,
} from "@/components/government-bonds/movement-form"
import {
  BondCouponForm,
  type CouponTarget,
} from "@/components/government-bonds/coupon-form"
import { Alert, AlertDescription } from "@/components/ui/alert"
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
  GovernmentBondDetails,
  BondMovement,
  PortfolioOverview,
} from "@/lib/api"
import { type ClosedSort, walletQuery } from "@/lib/investments/context"
import { detailPath } from "@/lib/asset-routes"
import { historyDate } from "@/lib/investments/history"
import { type PositionSort } from "@/lib/investments/position-summary"
import { cn } from "@/lib/utils"
import { apiResult } from "@/lib/client"
import { BondSummary } from "@/components/government-bonds/summary"
import { LotsTable } from "@/components/government-bonds/lots-table"
import { BondTimeline } from "@/components/government-bonds/timeline"

export function GovernmentBondDetailsView({
  initial,
  overview,
  sort,
  closedSort,
}: {
  initial: GovernmentBondDetails
  overview: PortfolioOverview
  sort: PositionSort
  closedSort: ClosedSort
}) {
  const { investmentMoney } = useMoney()
  const router = useRouter()
  const [data, setData] = useState(initial)
  const [dialog, setDialog] = useState<"create" | BondMovement | null>(null)
  const [shown, setShown] = useState<"create" | BondMovement>("create")
  if (dialog && dialog !== shown) setShown(dialog)
  const [coupon, setCoupon] = useState<CouponTarget | null>(null)
  const [couponShown, setCouponShown] = useState<CouponTarget | null>(null)
  if (coupon && coupon !== couponShown) setCouponShown(coupon)
  const [pending, setPending] = useState(false)
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  const { registerRef, openedFrom, finalFocus } = useOperationFocus()
  const couponTyped = useRef(false)
  const endpoint = detailEndpoint("government-bonds", initial)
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
        const response = await apiResult<GovernmentBondDetails>(endpoint)
        if (response.status === 404) {
          setMissing(true)
          return
        }
        if (!response.ok) throw new Error()
        setData(response.body as GovernmentBondDetails)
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
  async function refreshPrices() {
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
        "Não foi possível atualizar os preços. Os dados salvos continuam disponíveis."
      )
      setLoading(false)
    }
  }
  const { accountName, portfolioName } = scopeNames(overview)
  const multipleAccounts =
    new Set(data.lots.map((lot) => lot.investment_account_id)).size > 1
  // Where the bonds are: a sale goes to one of them.
  const holdings: Holding[] = [
    ...new Map(
      data.lots
        .filter((lot) => Number(lot.quantity) > 0)
        .map((lot): [string, Holding] => [
          `${lot.portfolio_id}:${lot.investment_account_id}`,
          {
            portfolioId: lot.portfolio_id,
            accountId: lot.investment_account_id,
          },
        ])
    ).values(),
  ]
  const { portfolioId, accountId } = operationScope(initial, data.movements)
  const matured = data.matured_on != null
  // A purchase newer than the Treasury's last price: the first movement's day.
  const firstPurchase = data.history.first_purchase_date
  const awaitingPrice =
    firstPurchase &&
    data.summary.price_date != null &&
    data.summary.price_date < firstPurchase &&
    !data.history.points.some((point) => point.price != null)
      ? firstPurchase
      : null
  // "Tesouro Direto · vence em 15/05/2035", then the context.
  const description = [
    "Tesouro Direto",
    `${matured ? "venceu" : "vence"} em ${historyDate(data.maturity)}`,
    initial.portfolio_id ? portfolioName(initial.portfolio_id) : null,
    initial.investment_account_id
      ? accountName(initial.investment_account_id)
      : null,
  ]
    .filter(Boolean)
    .join(" · ")
  const editing = shown !== "create" ? shown : undefined
  async function saved(movement: BondMovement) {
    setDialog(null)
    setMessage(null)
    if (movement.instrument_id !== data.instrument_id)
      router.replace(
        `${detailPath(movement.instrument_id)}?${walletQuery(initial.portfolio_id ?? undefined, sort)}`
      )
    else {
      await reload()
      setMessage(editing ? "Operação atualizada." : "Operação registrada.")
    }
  }
  async function couponSaved() {
    couponTyped.current = true
    setCoupon(null)
    setMessage(null)
    await reload()
    setMessage("Cupom salvo.")
  }
  const deletion = useMovementDeletion<BondMovement>({
    url: (movement) => `/api/government-bonds/movements/${movement.id}`,
    endpoint,
    backHref,
    reload,
    isEmpty: (body) => (body as GovernmentBondDetails).movements.length === 0,
    onDeleted: () => {
      openedFrom(null)
      setMessage("Operação excluída.")
    },
  })
  const deleting = deletion.deleting
  const deletingLabel =
    deleting?.movement_type === "coupon"
      ? "cupom"
      : deleting?.movement_type === "sale"
        ? "venda"
        : "compra"
  const feminine = deletingLabel !== "cupom"
  return (
    <TooltipProvider>
      <div className="grid min-w-0 gap-8">
        <PageHeader
          title={data.name}
          description={description}
          actions={
            <>
              <div className="mr-2">
                <MarketDataStatusLine
                  instrumentId={data.instrument_id}
                  initial={data.history.sync_status}
                  bond
                />
              </div>
              <Button
                ref={registerRef}
                disabled={missing || matured}
                onClick={() => {
                  setMessage(null)
                  openedFrom(null)
                  setDialog("create")
                }}
              >
                <Plus />
                Registrar operação
              </Button>
            </>
          }
        />
        {/* Always there: a region added along with its text is not announced. */}
        <p role="status" className="sr-only">
          {message}
        </p>
        {data.missing.length > 0 ? (
          <div className="grid gap-3">
            {data.missing.map((item) => (
              // One sentence and its action, as docs/interface.md asks of a notice.
              // No close button: it goes away when the coupon is typed.
              <Alert
                key={`${item.kind}:${item.date}:${item.portfolio_id}:${item.investment_account_id}`}
              >
                <AlertTriangle aria-hidden="true" />
                <AlertDescription>
                  <p>
                    {item.kind === "coupon" ? "Cupom" : "Parcela"} de{" "}
                    {historyDate(item.date)} sem valor nos dados do Tesouro
                    {multipleAccounts || holdings.length > 1
                      ? ` (${accountName(item.investment_account_id)})`
                      : ""}
                    .{" "}
                    {item.kind === "coupon" ? (
                      <Button
                        variant="link"
                        className="h-auto p-0 align-baseline"
                        onClick={() => {
                          couponTyped.current = false
                          setCoupon({
                            date: item.date,
                            portfolioId: item.portfolio_id,
                            accountId: item.investment_account_id,
                            quantity: item.quantity,
                          })
                        }}
                      >
                        Informar cupom
                      </Button>
                    ) : null}
                  </p>
                </AlertDescription>
              </Alert>
            ))}
          </div>
        ) : null}
        {missing ? (
          <p role="alert" className="text-sm text-muted-foreground">
            Este investimento não está mais disponível neste contexto. Volte à
            carteira para consultar a posição atual.
          </p>
        ) : (
          <>
            <BondSummary data={data} />
            {firstPrices ? (
              <InvestmentChartSkeleton />
            ) : awaitingPrice ? (
              // The Treasury publishes prices a few business days late: a
              // recent purchase has no price after it yet, and the chart
              // starts at the first movement.
              <p className="text-sm text-muted-foreground">
                O Tesouro publica os preços com cerca de três dias úteis de
                atraso. O último é de {historyDate(data.summary.price_date!)},
                antes da primeira compra; o gráfico aparece com o primeiro preço
                depois de {historyDate(awaitingPrice)}.
              </p>
            ) : (
              <InvestmentHistoryCharts
                history={data.history}
                currency="BRL"
                instrumentType="GOVERNMENT_BOND"
                label="Título"
              />
            )}
            {data.lots.length > 0 ? (
              <section
                className="grid min-w-0 gap-4"
                aria-labelledby="lots-title"
              >
                <h2 id="lots-title" className="text-lg font-medium">
                  Compras
                </h2>
                <LotsTable
                  data={data}
                  accountName={accountName}
                  multipleAccounts={multipleAccounts}
                />
                {data.summary.price_date ? (
                  <p className="text-sm text-muted-foreground">
                    Imposto e taxa estimados como se cada compra fosse vendida
                    pelo preço de venda de{" "}
                    {historyDate(data.summary.price_date)} no Tesouro.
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
                  aria-label="Atualizar preços"
                  disabled={loading}
                  onClick={() => void refreshPrices()}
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
                <BondTimeline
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
                  onEditCoupon={(event, movement) => {
                    setMessage(null)
                    openedFrom(movement.id)
                    setCoupon({
                      date: movement.movement_date,
                      portfolioId: event.portfolio_id,
                      accountId: event.investment_account_id,
                      quantity: movement.quantity,
                      movement,
                    })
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
                  Preços e pagamentos do Tesouro Transparente. A posição vale
                  pelo preço de venda, o que o Tesouro paga na venda. Cada
                  compra guarda a data e o preço; a venda sai das mais antigas
                  primeiro, na mesma plataforma.
                </li>
                <li>
                  Cupons e parcelas vão para os títulos em carteira no pregão
                  anterior ao pagamento: quem compra nesse pregão já paga o
                  preço sem o cupom. Antes de 2012 o Tesouro não publica o valor
                  dos cupons; o do Prefixado com Juros é sempre R$ 48,81 por
                  título, os demais vêm do extrato.
                </li>
                <li>
                  IR pela tabela regressiva (22,5% até 180 dias da compra, 20%
                  até 360, 17,5% até 720 e 15% depois), sobre o ganho da venda
                  ou do vencimento e sobre cada cupom. IOF nos primeiros 29
                  dias. A taxa de custódia sai da base do IR.
                </li>
                <li>
                  Taxa de custódia da B3: 0,20% ao ano sobre o valor dos títulos
                  (0,25% de 2019 a 2021 e 0,30% antes), dia a dia. Tesouro Selic
                  é isento até R$ 10.000 por CPF desde agosto de 2020. Era
                  cobrada em janeiro e julho até 2024; agora vai com a venda, o
                  cupom ou o vencimento. Educa+ e Renda+ só pagam em venda
                  antecipada e na parcela acima de 4 ou 6 salários mínimos.
                </li>
                <li>
                  O extrato da plataforma pode arredondar impostos e taxas de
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
            initialFocus={focusBond}
            finalFocus={finalFocus}
          >
            <BondMovementForm
              key={editing ? `edit:${editing.id}` : "create"}
              initialOverview={overview}
              initialPortfolioId={portfolioId}
              initialAccountId={accountId}
              initialBond={{
                code: data.code,
                name: data.name,
                maturity: data.maturity,
                coupons: data.coupons,
                installments: data.installments,
                active: data.active,
                last_day: data.last_day,
              }}
              holdings={holdings}
              movement={editing}
              onCancel={() => setDialog(null)}
              onPendingChange={setPending}
              onComplete={saved}
            />
          </DialogContent>
        </Dialog>
        <Dialog
          open={coupon !== null}
          onOpenChange={(open) => {
            if (!open && !pending) setCoupon(null)
          }}
        >
          <DialogContent
            className="max-h-[90vh] overflow-y-auto sm:max-w-xl"
            // From a notice, focus returns to its button, or to "Registrar"
            // once the coupon is typed and the notice goes away.
            finalFocus={
              couponShown?.movement
                ? finalFocus
                : () => (couponTyped.current ? registerRef.current : true)
            }
          >
            {couponShown ? (
              <BondCouponForm
                key={`${couponShown.date}:${couponShown.accountId}:${couponShown.movement?.id ?? "new"}`}
                code={data.code}
                name={data.name}
                target={couponShown}
                accountName={accountName}
                onCancel={() => setCoupon(null)}
                onPendingChange={setPending}
                onComplete={couponSaved}
              />
            ) : null}
          </DialogContent>
        </Dialog>
        <DeleteMovementDialog
          deletion={deletion}
          title={`Excluir ${feminine ? "esta" : "este"} ${deletingLabel}?`}
          description={
            deleting
              ? `${feminine ? "A" : "O"} ${deletingLabel} de ${historyDate(deleting.movement_date)} na plataforma ${accountName(deleting.investment_account_id)}, no valor de ${investmentMoney(deleting.amount, "BRL")}, será ${feminine ? "excluída" : "excluído"}. A posição, os cupons, o imposto e a taxa de custódia estimados serão recalculados.`
              : ""
          }
          confirm={
            deletingLabel === "cupom" ? "Excluir cupom" : "Excluir operação"
          }
          finalFocus={finalFocus}
        />
      </div>
    </TooltipProvider>
  )
}
