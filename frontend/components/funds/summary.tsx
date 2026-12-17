"use client"

import { Metric } from "@/components/shared/metric-grid"
import {
  Change,
  Money,
  Percent,
  moneyOrUnavailable,
} from "@/components/shared/figure"
import type { FundDetails } from "@/lib/api"
import { sumDecimals } from "@/lib/investments/position-summary"

/** The summary strip: gross value first, then invested, result and net. */
export function FundSummary({ data }: { data: FundDetails }) {
  const summary = data.summary
  const pension = data.product === "pension"
  const closed = Number(summary.quantity) === 0
  const applications = data.movements.filter(
    (item) => item.movement_type === "subscription"
  ).length
  const withheld = sumDecimals([
    ...data.movements.map((item) => item.withholding_tax),
    ...data.movements.map((item) => item.iof),
    summary.come_cotas_amount,
  ])
  const iofPaid = Number(sumDecimals(data.movements.map((item) => item.iof)))
  // Closed, the result is what the redemptions paid out net of the taxes
  // withheld, less what was invested; before the IR it goes in the detail.
  const shown =
    closed && summary.result != null
      ? sumDecimals([summary.result, `-${withheld}`])
      : summary.result
  // Time-weighted: after the tax withheld when closed, as the value shown.
  const shownPercentage = closed
    ? summary.net_result_percentage
    : summary.result_percentage
  // One application needs no count: the history and the table show it.
  const counted =
    applications > 1
      ? `${applications} ${pension ? "aportes" : "aplicações"}`
      : null
  const taxes = sumDecimals([summary.tax ?? "0", summary.iof ?? "0"])
  return (
    <section className="grid min-w-0 gap-4" aria-label="Resumo da posição">
      <dl className="grid min-w-0 grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {closed ? (
          // Result third, as for an open fund; the tax withheld after it.
          <>
            <Metric
              label="Total resgatado"
              value={moneyOrUnavailable(summary.sales)}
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
                      <Change amount={summary.result} currency="BRL" /> antes do{" "}
                      {iofPaid > 0 ? "IR e IOF" : "IR"}
                    </span>
                  </>
                )
              }
            />
            <Metric
              label={iofPaid > 0 ? "IR e IOF retidos" : "IR retido"}
              value={moneyOrUnavailable(withheld)}
              detail={
                Number(summary.come_cotas_amount) > 0 ? (
                  <>
                    inclui{" "}
                    <Money value={summary.come_cotas_amount} currency="BRL" />{" "}
                    de come-cotas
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
              detail={summary.quota == null ? "Aguardando a cota da CVM" : null}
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
                  </>
                )
              }
            />
            <Metric
              label="Valor líquido"
              value={moneyOrUnavailable(summary.net_value)}
              detail={
                summary.net_value != null && Number(taxes) > 0 ? (
                  <>
                    após <Money value={taxes} currency="BRL" /> de{" "}
                    {Number(summary.iof ?? 0) > 0 ? "IR e IOF" : "IR"} estimados
                  </>
                ) : null
              }
            />
          </>
        )}
      </dl>
      {data.position?.sync.status === "error" ? (
        <p className="text-sm text-muted-foreground">
          Falha na atualização; os valores usam as últimas cotas salvas.
        </p>
      ) : null}
    </section>
  )
}
