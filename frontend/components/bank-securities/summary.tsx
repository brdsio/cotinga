"use client"

import { Metric } from "@/components/shared/metric-grid"
import { Change, Money, Percent } from "@/components/shared/figure"
import type { BankSecurityDetails } from "@/lib/api"
import { historyDate } from "@/lib/investments/history"
import { sumDecimals } from "@/lib/investments/position-summary"

export function BankSummary({ data }: { data: BankSecurityDetails }) {
  const summary = data.summary
  const closed = data.position == null
  const applications = data.movements.filter(
    (item) => item.movement_type === "application"
  ).length
  const counted = applications > 1 ? `${applications} aplicações` : null
  const withheld = summary.taxes_paid
  const shown = closed
    ? sumDecimals([summary.result, `-${withheld}`])
    : summary.result
  // Time-weighted: after the IR withheld when closed, as the value shown.
  const shownPercentage = closed
    ? summary.net_result_percentage
    : summary.result_percentage
  const estimated = sumDecimals([summary.tax, summary.iof])
  const redeemed = data.movements.some(
    (item) => item.movement_type !== "application"
  )
  return (
    <section className="grid min-w-0 gap-4" aria-label="Resumo da posição">
      <dl className="grid min-w-0 grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {closed ? (
          <>
            <Metric
              label="Total resgatado"
              value={<Money value={summary.proceeds} currency="BRL" />}
            />
            <Metric
              label="Valor investido"
              value={<Money value={summary.purchases} currency="BRL" />}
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
                  </>
                )
              }
            />
            <Metric
              label={data.exempt ? "IR retido" : "IR e IOF retidos"}
              value={<Money value={withheld} currency="BRL" />}
              detail={data.exempt ? "isento de IR" : null}
            />
          </>
        ) : (
          <>
            <Metric
              label="Valor bruto"
              value={<Money value={summary.value} currency="BRL" />}
              detail={`na curva em ${historyDate(summary.value_date)}`}
            />
            <Metric
              label="Valor investido"
              value={<Money value={summary.cost} currency="BRL" />}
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
              value={<Money value={summary.net_value} currency="BRL" />}
              detail={
                data.exempt ? (
                  "isento de IR"
                ) : Number(estimated) > 0 ? (
                  <>
                    após <Money value={estimated} currency="BRL" /> de IR
                    estimado
                  </>
                ) : null
              }
            />
          </>
        )}
      </dl>
      {!closed && redeemed ? (
        // Why Valor bruto − Valor investido does not add up to the Resultado.
        <p className="text-sm text-muted-foreground">
          O resultado inclui <Change amount={summary.realized} currency="BRL" />{" "}
          realizados em resgates
          {Number(withheld) > 0 ? (
            <>
              {" "}
              · <Money value={withheld} currency="BRL" /> de{" "}
              {data.exempt ? "IR retido" : "IR e IOF retidos"}
            </>
          ) : null}
          .
        </p>
      ) : null}
    </section>
  )
}
