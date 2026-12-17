"use client"

import { Metric } from "@/components/shared/metric-grid"
import { Change, Money, Percent } from "@/components/shared/figure"
import type { CorporateDebtDetails } from "@/lib/api"
import { historyDate } from "@/lib/investments/history"
import { sumDecimals } from "@/lib/investments/position-summary"

const PRICE_SOURCES: Record<string, string> = {
  curve: "pela curva da compra",
  cvm: "pelo valor por certificado de",
  purchase: "pelo preço da compra",
}

export function CorporateSummary({ data }: { data: CorporateDebtDetails }) {
  const summary = data.summary
  const closed = data.position == null
  const purchases = data.movements.filter(
    (item) => item.movement_type === "purchase"
  ).length
  const counted = purchases > 1 ? `${purchases} compras` : null
  const shown = closed
    ? sumDecimals([summary.result, `-${summary.taxes_paid}`])
    : summary.result
  // Time-weighted: after the tax withheld when closed, as the value shown.
  const shownPercentage = closed
    ? summary.net_result_percentage
    : summary.result_percentage
  const estimated = sumDecimals([summary.tax, summary.iof])
  const income = Number(summary.income) > 0 ? "inclui juros" : null
  // A debenture bought above or below the issue's curve: both values.
  const issue = summary.issue_value
  const issueShown =
    issue != null &&
    Number(issue) > 0 &&
    Math.abs(Number(summary.market_value) / Number(issue) - 1) >= 0.001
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
                    {income ? ` · ${income}` : null}
                  </>
                )
              }
            />
            <Metric
              label="IR e IOF retidos"
              value={<Money value={summary.taxes_paid} currency="BRL" />}
              detail={data.exempt ? "isento de IR" : null}
            />
          </>
        ) : (
          <>
            <Metric
              label="Valor bruto"
              value={<Money value={summary.market_value} currency="BRL" />}
              detail={
                <>
                  {summary.price_source
                    ? summary.price_source === "cvm" && summary.price_date
                      ? `${PRICE_SOURCES.cvm} ${historyDate(summary.price_date).slice(3)}`
                      : `${PRICE_SOURCES[summary.price_source] ?? "pelo preço"}${summary.price_date && summary.price_source !== "purchase" ? ` de ${historyDate(summary.price_date)}` : ""}`
                    : null}
                  {issueShown ? (
                    <>
                      {" "}
                      · <Money value={issue} currency="BRL" /> na curva da
                      emissão
                    </>
                  ) : null}
                </>
              }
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
                    {income ? ` · ${income}` : null}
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
    </section>
  )
}
