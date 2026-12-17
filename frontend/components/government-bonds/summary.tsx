"use client"

import { Metric } from "@/components/shared/metric-grid"
import {
  Change,
  Money,
  Percent,
  moneyOrUnavailable,
} from "@/components/shared/figure"
import type { GovernmentBondDetails } from "@/lib/api"
import { sumDecimals } from "@/lib/investments/position-summary"

/** "inclui cupons", "inclui parcelas": what the result adds besides the price. */
function incomeNote(data: GovernmentBondDetails) {
  if (Number(data.summary.income) <= 0) return null
  return data.installments ? "inclui parcelas" : "inclui cupons"
}

/** The summary strip: gross value first, then invested, result and net. */
export function BondSummary({ data }: { data: GovernmentBondDetails }) {
  const summary = data.summary
  const closed = Number(summary.quantity) === 0
  const purchases = data.movements.filter(
    (item) => item.movement_type === "purchase"
  ).length
  const counted = purchases > 1 ? `${purchases} compras` : null
  const withheld = sumDecimals([summary.taxes_paid, summary.custody_paid])
  // Closed, the result is after what sales, coupons and maturity withheld.
  const shown =
    closed && summary.result != null
      ? sumDecimals([summary.result, `-${withheld}`])
      : summary.result
  // Time-weighted: after the tax withheld when closed, as the value shown.
  const shownPercentage = closed
    ? summary.net_result_percentage
    : summary.result_percentage
  const estimated = sumDecimals([
    summary.tax ?? "0",
    summary.iof ?? "0",
    summary.custody ?? "0",
  ])
  const note = incomeNote(data)
  return (
    <section className="grid min-w-0 gap-4" aria-label="Resumo da posição">
      <dl className="grid min-w-0 grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {closed ? (
          <>
            <Metric
              label="Total resgatado"
              value={moneyOrUnavailable(summary.proceeds)}
            />
            <Metric
              label="Valor investido"
              value={moneyOrUnavailable(summary.purchases)}
              detail={counted}
            />
            <Metric
              label="Resultado"
              value={<Change amount={shown} currency="BRL" />}
              detail={
                shownPercentage == null ? null : (
                  <>
                    <Percent ratio={shownPercentage} /> ·{" "}
                    <span className="whitespace-nowrap">
                      <Change amount={summary.result} currency="BRL" /> antes do
                      IR
                    </span>
                    {note ? ` · ${note}` : null}
                  </>
                )
              }
            />
            <Metric
              label="IR e taxa retidos"
              value={moneyOrUnavailable(withheld)}
              detail={
                Number(summary.custody_paid) > 0 ? (
                  <>
                    inclui <Money value={summary.custody_paid} currency="BRL" />{" "}
                    de taxa de custódia
                  </>
                ) : null
              }
            />
          </>
        ) : (
          <>
            <Metric
              label="Valor bruto"
              value={moneyOrUnavailable(summary.market_value)}
              detail={
                summary.price == null ? "Aguardando o preço do Tesouro" : null
              }
            />
            <Metric
              label="Valor investido"
              value={moneyOrUnavailable(summary.cost)}
              detail={counted}
            />
            <Metric
              label="Resultado"
              value={<Change amount={shown} currency="BRL" />}
              detail={
                shownPercentage == null ? null : (
                  <>
                    <Percent ratio={shownPercentage} /> · antes do IR
                    {note ? ` · ${note}` : null}
                  </>
                )
              }
            />
            <Metric
              label="Valor líquido"
              value={moneyOrUnavailable(summary.net_value)}
              detail={
                summary.net_value != null && Number(estimated) > 0 ? (
                  <>
                    após <Money value={estimated} currency="BRL" /> de IR e taxa
                    estimados
                  </>
                ) : null
              }
            />
          </>
        )}
      </dl>
      {data.position?.sync.status === "error" ? (
        <p className="text-sm text-muted-foreground">
          Falha na atualização; os valores usam os últimos preços salvos.
        </p>
      ) : null}
    </section>
  )
}
