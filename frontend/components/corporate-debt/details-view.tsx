"use client"

import { useCallback, useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { AlertTriangle, Plus } from "lucide-react"
import { PageHeader } from "@/components/shared/page-header"
import {
  MarketDataStatusLine,
  useMarketDataPolling,
} from "@/components/investments/market-data-status"
import {
  CorporateMovementForm,
  focusCorporate,
  type CorporateHoldingChoice,
} from "@/components/corporate-debt/movement-form"
import {
  titleDetails,
  type PickedTitle,
} from "@/components/corporate-debt/picker"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent } from "@/components/ui/dialog"
import { TooltipProvider } from "@/components/ui/tooltip"
import { InvestmentHistoryCharts } from "@/components/investments/history-charts"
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
  CorporateDebtDetails,
  CorporateMovement,
  PortfolioOverview,
} from "@/lib/api"
import { corporateQuantity, movementNames } from "@/lib/corporate-debt/format"
import { type ClosedSort } from "@/lib/investments/context"
import { historyDate } from "@/lib/investments/history"
import { type PositionSort } from "@/lib/investments/position-summary"
import { apiResult } from "@/lib/client"
import { CorporateSummary } from "@/components/corporate-debt/summary"
import { LotsTable } from "@/components/corporate-debt/lots-table"
import { CorporateTimeline } from "@/components/corporate-debt/timeline"

export function CorporateDebtDetailsView({
  initial,
  overview,
  sort,
  closedSort,
}: {
  initial: CorporateDebtDetails
  overview: PortfolioOverview
  sort: PositionSort
  closedSort: ClosedSort
}) {
  const { investmentMoney } = useMoney()
  const [data, setData] = useState(initial)
  const [dialog, setDialog] = useState<
    "create" | { payment: string } | CorporateMovement | null
  >(null)
  const [shown, setShown] = useState<
    "create" | { payment: string } | CorporateMovement
  >("create")
  if (dialog && dialog !== shown) setShown(dialog)
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  const { registerRef, openedFrom, finalFocus } = useOperationFocus()
  const endpoint = detailEndpoint("corporate-debt", initial)
  const closed = data.movements.length > 0 && data.position == null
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
      try {
        const response = await apiResult<CorporateDebtDetails>(endpoint)
        if (response.status === 404) {
          setMissing(true)
          return
        }
        if (!response.ok) throw new Error()
        setData(response.body as CorporateDebtDetails)
        setMissing(false)
      } catch {
        if (!quiet)
          setMessage(
            "Não foi possível atualizar a posição e o histórico. Recarregue a página."
          )
      }
    },
    [endpoint]
  )
  const reloadQuietly = useCallback(() => reload(true), [reload])
  useMarketDataPolling(data.instrument_id, reloadQuietly)
  const { accountName, portfolioName } = scopeNames(overview)
  const multipleAccounts =
    new Set(data.lots.map((lot) => lot.investment_account_id)).size > 1
  const holdings: CorporateHoldingChoice[] = [
    ...new Map(
      data.lots.map((lot): [string, CorporateHoldingChoice] => [
        `${lot.portfolio_id}:${lot.investment_account_id}`,
        { portfolioId: lot.portfolio_id, accountId: lot.investment_account_id },
      ])
    ).values(),
  ]
  const { portfolioId, accountId } = operationScope(initial, data.movements)
  const title: PickedTitle = {
    code: data.code,
    name: data.name,
    kind: data.kind,
    product: data.product,
    issuer: data.issuer,
    maturity: data.maturity,
    rate_label: data.rate_label,
    exempt: data.exempt,
    situation: data.situation,
    indexer: data.indexer,
    rate: data.rate,
  }
  const kindName =
    data.product === "DEB"
      ? data.exempt
        ? "Debênture incentivada"
        : "Debênture"
      : data.product
  const description = [
    kindName,
    data.issuer,
    data.maturity
      ? `${closed && data.closed_on ? "resgatada em " + historyDate(data.closed_on) : "vence em " + historyDate(data.maturity)}`
      : null,
    initial.portfolio_id ? portfolioName(initial.portfolio_id) : null,
    initial.investment_account_id
      ? accountName(initial.investment_account_id)
      : null,
  ]
    .filter(Boolean)
    .join(" · ")
  const editing =
    shown !== "create" && "id" in shown
      ? (shown as CorporateMovement)
      : undefined
  const paymentMonth =
    shown !== "create" && "payment" in shown ? shown.payment : undefined
  async function saved() {
    setDialog(null)
    setMessage(null)
    await reload()
    setMessage(editing ? "Operação atualizada." : "Operação registrada.")
  }
  const deletion = useMovementDeletion<CorporateMovement>({
    url: (movement) => `/api/corporate-debt/movements/${movement.id}`,
    endpoint,
    backHref,
    reload,
    isEmpty: (body) => (body as CorporateDebtDetails).movements.length === 0,
    onDeleted: () => {
      openedFrom(null)
      setMessage("Operação excluída.")
    },
  })
  const deleting = deletion.deleting
  return (
    <TooltipProvider>
      <div className="grid min-w-0 gap-8">
        <PageHeader
          title={data.name}
          description={description}
          actions={
            <>
              {data.kind === "debenture" ? (
                <div className="mr-2">
                  <MarketDataStatusLine
                    instrumentId={data.instrument_id}
                    initial={data.history.sync_status}
                    bond
                  />
                </div>
              ) : null}
              <Button
                ref={registerRef}
                disabled={missing || (closed && data.closed_on != null)}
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
        {data.unpaid.length > 0 ||
        data.possible_payments.length > 0 ||
        data.value_jumps.length > 0 ? (
          <div className="grid gap-3">
            {data.unpaid.map((item) => (
              <Alert
                key={`unpaid:${item.date}:${item.label}:${item.investment_account_id}`}
              >
                <AlertTriangle aria-hidden="true" />
                <AlertDescription>
                  <p>
                    Pagamento não liquidado pelo emissor:{" "}
                    {item.label.toLocaleLowerCase("pt-BR")} de{" "}
                    {historyDate(item.date)} (
                    {investmentMoney(item.unit_value, "BRL", true)} por título).
                  </p>
                </AlertDescription>
              </Alert>
            ))}
            {data.value_jumps.map((jump) => (
              // The value counts as reported: the notice says what to check.
              <Alert key={`jump:${jump.month}`}>
                <AlertTriangle aria-hidden="true" />
                <AlertDescription>
                  <p>
                    O valor por certificado foi de{" "}
                    {investmentMoney(jump.before, "BRL", true)} para{" "}
                    {investmentMoney(jump.after, "BRL", true)} em{" "}
                    {historyDate(jump.month).slice(3)}
                    {jump.quantity_before != null &&
                    jump.quantity_after != null &&
                    Number(jump.quantity_before) !== Number(jump.quantity_after)
                      ? `, e a quantidade da série, de ${corporateQuantity.format(Number(jump.quantity_before))} para ${corporateQuantity.format(Number(jump.quantity_after))}`
                      : ""}
                    . Pode ser erro na informação: confira no extrato.
                  </p>
                </AlertDescription>
              </Alert>
            ))}
            {data.possible_payments.map((month) => (
              <Alert key={`possible:${month}`}>
                <AlertTriangle aria-hidden="true" />
                <AlertDescription>
                  <p>
                    O valor por certificado caiu em{" "}
                    {historyDate(month).slice(3)} sem pagamento informado.{" "}
                    <Button
                      variant="link"
                      className="h-auto p-0 align-baseline"
                      onClick={() => setDialog({ payment: month })}
                    >
                      Informar pagamento
                    </Button>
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
            <CorporateSummary data={data} />
            {data.history.points.length > 1 ? (
              <InvestmentHistoryCharts
                history={data.history}
                currency="BRL"
                instrumentType={
                  data.kind === "debenture" ? "DEBENTURE" : "SECURITIZED"
                }
                label="Título"
              />
            ) : (
              <p className="text-sm text-muted-foreground">
                O gráfico aparece com o segundo dia de preço depois da primeira
                compra.
              </p>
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
                <p className="text-sm text-muted-foreground">
                  {titleDetails(title)}.
                </p>
              </section>
            ) : null}
            <section
              className="grid min-w-0 gap-4"
              aria-labelledby="history-title"
            >
              <h2 id="history-title" className="text-lg font-medium">
                Histórico do investimento
              </h2>
              <CorporateTimeline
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
            </section>
            <details className="text-sm text-muted-foreground">
              <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
                Sobre o cálculo
              </summary>
              <ul className="mt-3 grid gap-2">
                {data.kind === "debenture" ? (
                  <>
                    <li>
                      A debênture vale pela curva da compra: parte do preço pago
                      e chega ao PU na curva da emissão (valor nominal mais
                      juros pela taxa da emissão) no vencimento. Quem compra com
                      deságio ganha a própria taxa, não um lucro no dia da
                      compra. É uma estimativa: a curva exata descontaria cada
                      pagamento futuro pela taxa da compra. Não é o preço de
                      mercado.
                    </li>
                    <li>
                      Juros, amortizações, prêmios e vencimento entram sozinhos,
                      para quem tinha a debênture antes do dia do pagamento. A
                      amortização devolve parte do custo, na proporção do valor
                      pago sobre o PU na curva da véspera. Pagamento não
                      liquidado pelo emissor não conta como recebido.
                    </li>
                  </>
                ) : (
                  <>
                    <li>
                      O certificado vale o valor por certificado da série,
                      remarcado uma vez por mês e com algumas semanas de atraso.
                      Até o primeiro informe depois da compra, vale o preço
                      pago. Um salto do valor conta como informado, com aviso.
                    </li>
                    <li>
                      Juros e amortização são informados por mês, não por dia:
                      contam no último dia do mês para quem tinha o certificado
                      quando o mês começou. Quando o valor por certificado cai
                      sem pagamento informado, o Cotinga avisa e você informa
                      pelo extrato.
                    </li>
                  </>
                )}
                <li>
                  IR pela tabela regressiva (22,5% até 180 dias da compra a 15%
                  depois de 720) sobre juros e ganhos, e IOF nos primeiros 29
                  dias de uma venda. Debêntures incentivadas (Lei 12.431), CRI e
                  CRA são isentos para pessoa física.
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
            initialFocus={focusCorporate}
            finalFocus={finalFocus}
          >
            <CorporateMovementForm
              key={
                editing
                  ? `edit:${editing.id}`
                  : paymentMonth
                    ? `payment:${paymentMonth}`
                    : "create"
              }
              kind={data.kind}
              initialOverview={overview}
              initialPortfolioId={portfolioId}
              initialAccountId={accountId}
              initialTitle={title}
              holdings={holdings}
              movement={editing}
              initialType={paymentMonth ? "payment" : undefined}
              initialDate={paymentMonth ? lastDayOf(paymentMonth) : undefined}
              onCancel={() => setDialog(null)}
              onPendingChange={setPending}
              onComplete={saved}
            />
          </DialogContent>
        </Dialog>
        <DeleteMovementDialog
          deletion={deletion}
          title="Excluir esta operação?"
          description={
            deleting
              ? `${movementNames[deleting.movement_type]} de ${historyDate(deleting.movement_date)} na plataforma ${accountName(deleting.investment_account_id)}, no valor de ${investmentMoney(deleting.amount, "BRL")}. A posição, os pagamentos e o imposto estimado serão recalculados.`
              : ""
          }
          confirm="Excluir operação"
          finalFocus={finalFocus}
        />
      </div>
    </TooltipProvider>
  )
}

/** The month's last day (ISO), capped at today: a payment's default date. */
function lastDayOf(month: string) {
  const [year, number] = month.split("-").map(Number)
  const last = new Date(Date.UTC(year, number, 0)).toISOString().slice(0, 10)
  const today = new Date().toLocaleDateString("en-CA")
  return last < today ? last : today
}
