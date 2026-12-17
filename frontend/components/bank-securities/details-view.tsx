"use client"

import { useCallback, useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { Plus } from "lucide-react"
import { PageHeader } from "@/components/shared/page-header"
import {
  BankMovementForm,
  focusBank,
  type BankHolding,
} from "@/components/bank-securities/movement-form"
import { cnpjRoot } from "@/components/bank-securities/issuer-picker"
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
  BankSecurityDetails,
  BankIssuer,
  BankMovement,
  BankTitle,
  PortfolioOverview,
} from "@/lib/api"
import { type ClosedSort } from "@/lib/investments/context"
import { historyDate } from "@/lib/investments/history"
import { type PositionSort } from "@/lib/investments/position-summary"
import { apiResult } from "@/lib/client"
import { movementNames } from "@/lib/bank-securities/format"
import { BankSummary } from "@/components/bank-securities/summary"
import { LotsTable } from "@/components/bank-securities/lots-table"
import { BankTimeline } from "@/components/bank-securities/timeline"

/** "conglomerado Itaú Unibanco (C0080099)", or the institution alone. */
function groupText(issuer: BankIssuer) {
  if (!issuer.group || issuer.group === issuer.cnpj) return "sem conglomerado"
  return `conglomerado ${issuer.group_name} (${issuer.group})`
}

/** "3/2025": a quarter of the registry. */
const quarter = (period: string) =>
  period.length === 6 ? `${Number(period.slice(4))}/${period.slice(0, 4)}` : ""

/** The issuer, its conglomerate and the guarantee: what the FGC limit counts. */
function IssuerSection({ data }: { data: BankSecurityDetails }) {
  const issuer = data.issuer
  const then = data.issuer_then
  return (
    <section className="grid min-w-0 gap-2" aria-labelledby="issuer-title">
      <h2 id="issuer-title" className="text-lg font-medium">
        Emissor
      </h2>
      <p className="text-sm">
        {issuer.name} · CNPJ {cnpjRoot(issuer.cnpj)}
        {issuer.segment ? ` · ${issuer.segment}` : ""}
      </p>
      <p className="text-sm text-muted-foreground">
        {issuer.period
          ? `No cadastro do Banco Central de ${quarter(issuer.period)}: ${groupText(issuer)}${issuer.status && issuer.status !== "A" ? `, ${issuer.status_name?.toLocaleLowerCase("pt-BR")}` : ""}. `
          : "Emissor fora do cadastro do Banco Central baixado. "}
        {`Garantido pelo ${issuer.guarantor} até R$ 250 mil por CPF e conglomerado.`}
      </p>
      {then ? (
        <p className="text-sm text-muted-foreground">
          No cadastro de {quarter(then.period)}, o mais perto da primeira
          aplicação, o emissor estava no {groupText(then)}.
        </p>
      ) : null}
    </section>
  )
}

export function BankSecurityDetailsView({
  initial,
  overview,
  sort,
  closedSort,
}: {
  initial: BankSecurityDetails
  overview: PortfolioOverview
  sort: PositionSort
  closedSort: ClosedSort
}) {
  const { investmentMoney } = useMoney()
  const [data, setData] = useState(initial)
  const [dialog, setDialog] = useState<"create" | BankMovement | null>(null)
  const [shown, setShown] = useState<"create" | BankMovement>("create")
  if (dialog && dialog !== shown) setShown(dialog)
  // The operation form saving: its dialog stays open meanwhile.
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  const { registerRef, openedFrom, finalFocus } = useOperationFocus()
  const endpoint = detailEndpoint("bank-securities", initial)
  const closed = data.movements.length > 0 && data.position == null
  const backHref = useInvestmentCrumbs({
    initial,
    name: data.name,
    closed,
    overview,
    sort,
    closedSort,
  })
  const reload = useCallback(async () => {
    try {
      const response = await apiResult<BankSecurityDetails>(endpoint)
      if (response.status === 404) {
        setMissing(true)
        return
      }
      if (!response.ok) throw new Error()
      setData(response.body as BankSecurityDetails)
      setMissing(false)
    } catch {
      setMessage(
        "Não foi possível atualizar a posição e o histórico. Recarregue a página."
      )
    }
  }, [endpoint])
  const { accountName, portfolioName } = scopeNames(overview)
  const multipleAccounts =
    new Set(data.lots.map((lot) => lot.investment_account_id)).size > 1
  const holdings: BankHolding[] = [
    ...new Map(
      data.lots.map((lot): [string, BankHolding] => [
        `${lot.portfolio_id}:${lot.investment_account_id}`,
        { portfolioId: lot.portfolio_id, accountId: lot.investment_account_id },
      ])
    ).values(),
  ]
  const { portfolioId, accountId } = operationScope(initial, data.movements)
  const matured = data.matured_on != null
  const title: BankTitle = {
    instrument_id: data.instrument_id,
    code: data.code,
    name: data.name,
    product: data.product,
    kind: data.kind,
    issuer_cnpj: data.issuer.cnpj,
    issuer_name: data.issuer.name,
    indexer: data.indexer,
    rate: data.rate,
    rate_label: data.rate_label,
    maturity: data.maturity,
    daily_liquidity: data.daily_liquidity,
    by_unit: data.by_unit,
    holdings: holdings.map((item) => ({
      portfolio_id: item.portfolioId,
      investment_account_id: item.accountId,
    })),
  }
  // "CDB · liquidez diária · vence em 04/01/2027", then the context.
  const description = [
    data.product,
    data.daily_liquidity ? "liquidez diária" : null,
    `${matured ? "venceu" : "vence"} em ${historyDate(data.maturity)}`,
    initial.portfolio_id ? portfolioName(initial.portfolio_id) : null,
    initial.investment_account_id
      ? accountName(initial.investment_account_id)
      : null,
  ]
    .filter(Boolean)
    .join(" · ")
  const editing = shown !== "create" ? shown : undefined
  async function saved() {
    setDialog(null)
    setMessage(null)
    await reload()
    setMessage(editing ? "Operação atualizada." : "Operação registrada.")
  }
  const deletion = useMovementDeletion<BankMovement>({
    url: (movement) => `/api/bank-securities/movements/${movement.id}`,
    endpoint,
    backHref,
    reload,
    isEmpty: (body) => (body as BankSecurityDetails).movements.length === 0,
    onDeleted: () => {
      openedFrom(null)
      setMessage("Operação excluída.")
    },
  })
  const deleting = deletion.deleting
  const deletingLabel = deleting
    ? movementNames[deleting.movement_type].toLocaleLowerCase("pt-BR")
    : "operação"
  return (
    <TooltipProvider>
      <div className="grid min-w-0 gap-8">
        <PageHeader
          title={data.name}
          description={description}
          actions={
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
          }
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
            <BankSummary data={data} />
            <InvestmentHistoryCharts
              history={data.history}
              currency="BRL"
              instrumentType={
                data.kind === "deposit" ? "BANK_DEPOSIT" : "BANK_SECURITY"
              }
              label="Título"
            />
            {data.lots.length > 0 ? (
              <section
                className="grid min-w-0 gap-4"
                aria-labelledby="lots-title"
              >
                <h2 id="lots-title" className="text-lg font-medium">
                  Aplicações
                </h2>
                <LotsTable
                  data={data}
                  accountName={accountName}
                  multipleAccounts={multipleAccounts}
                />
                <p className="text-sm text-muted-foreground">
                  {data.exempt
                    ? `Valor na curva em ${historyDate(data.summary.value_date)}. ${data.product} é isenta de IR para pessoa física.`
                    : `Imposto estimado como se cada aplicação fosse resgatada pelo valor na curva em ${historyDate(data.summary.value_date)}.`}
                  {data.summary.projected_maturity_value
                    ? ` No vencimento, com o ${data.indexer === "ipca" ? "último IPCA" : data.indexer === "prefixado" ? "título" : "último CDI"} mantido, o valor bruto seria de ${investmentMoney(data.summary.projected_maturity_value, "BRL")}.`
                    : null}
                </p>
              </section>
            ) : null}
            <IssuerSection data={data} />
            <section
              className="grid min-w-0 gap-4"
              aria-labelledby="history-title"
            >
              <h2 id="history-title" className="text-lg font-medium">
                Histórico do investimento
              </h2>
              <BankTimeline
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
                <li>
                  Marcado na curva: cada aplicação rende pela taxa do título
                  desde a própria data, sem preço de mercado. % do CDI e CDI +
                  taxa usam o CDI de cada dia útil (Banco Central, série 12),
                  que rende no dia útil seguinte; prefixado e a taxa real do
                  IPCA+ rendem por dia útil, na base 252.
                </li>
                <li>
                  IPCA+ como a NTN-B: o índice muda no dia 15 de cada mês pelo
                  IPCA do mês, e entre dois dias 15 cresce pro rata por dias
                  corridos. Mês sem IPCA divulgado repete o último.
                </li>
                <li>
                  O resgate sai das aplicações mais antigas primeiro, na mesma
                  plataforma. O resgate total fecha o título pelo valor que o
                  banco pagou. No vencimento, o que resta é resgatado pelo valor
                  na curva.
                </li>
                <li>
                  IR pela tabela regressiva (22,5% até 180 dias da aplicação,
                  20% até 360, 17,5% até 720 e 15% depois) e IOF nos primeiros
                  29 dias. LCI, LCA e LCD são isentas para pessoa física.
                </li>
                <li>
                  O emissor e o conglomerado vêm do cadastro trimestral do Banco
                  Central (IF.data). O FGC garante até R$ 250 mil por CPF e
                  conglomerado, e R$ 1 milhão a cada quatro anos; cooperativas
                  têm o FGCoop.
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
            initialFocus={focusBank}
            finalFocus={finalFocus}
          >
            <BankMovementForm
              key={editing ? `edit:${editing.id}` : "create"}
              initialOverview={overview}
              initialPortfolioId={portfolioId}
              initialAccountId={accountId}
              initialTitle={title}
              holdings={holdings}
              movement={editing}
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
              ? `${movementNames[deleting.movement_type]} de ${historyDate(deleting.movement_date)} na plataforma ${accountName(deleting.investment_account_id)}, no valor de ${investmentMoney(deleting.amount, "BRL")}. A posição e o imposto estimado serão recalculados.`
              : ""
          }
          confirm={`Excluir ${deletingLabel}`}
          finalFocus={finalFocus}
        />
      </div>
    </TooltipProvider>
  )
}
