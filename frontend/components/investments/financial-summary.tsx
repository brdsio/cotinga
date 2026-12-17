"use client"

import type { ListedDetails } from "@/lib/api"
import {
  Money,
  Percent,
  ResultChange,
  resultDetail,
} from "@/components/shared/figure"
import { Metric } from "@/components/shared/metric-grid"
import { instrumentUnit } from "@/lib/investments/terminology"
import { quantityFormat } from "@/lib/investments/format"
import { sameDayClosures } from "@/lib/investments/history"
export function InvestmentFinancialSummary({ data }: { data: ListedDetails }) {
  const summary = data.history.summary
  const currentPrice =
    data.position?.current_price ?? data.position?.last_close ?? null
  const quantityLabel = `${quantityFormat.format(Number(summary.quantity))} ${instrumentUnit(data.instrument_type, Number(summary.quantity) !== 1)}`
  // The listed builder fills every summary field; the type says "may be absent".
  const result = summary.economic_result ?? null
  const invested = Number(summary.net_purchases)
  // Time-weighted when the API has it (not for a short, over the sale).
  const resultPercentage =
    result == null
      ? null
      : summary.result_percentage != null
        ? summary.result_percentage
        : invested > 0
          ? String(Number(result) / invested)
          : null
  const distributions =
    summary.distributions_accounted ?? summary.distributions_received
  const detail = resultDetail(resultPercentage, distributions)
  const money = (value: string | null | undefined, unit = false) =>
    value == null ? (
      "Indisponível"
    ) : (
      <Money value={value} currency={data.currency} unit={unit} />
    )
  const closed = !data.position && Number(summary.quantity) === 0
  const trades = data.history.events.filter(
    (event) => event.trade_id && event.date
  )
  const traded = (type: string, total: string | null | undefined) => {
    const amount = trades
      .filter((event) => event.type === type)
      // Today's units, so buys and sells across a split are comparable.
      .reduce(
        (sum, event) =>
          sum + Number(event.adjusted_quantity ?? event.quantity ?? 0),
        0
      )
    if (!amount) return null
    return (
      <>
        {quantityFormat.format(amount)}{" "}
        {instrumentUnit(data.instrument_type, amount !== 1)} · PM{" "}
        {money(String(Number(total ?? 0) / amount), true)}
      </>
    )
  }
  // The closing sale in the history says when and after how long.
  const closedBySale = data.history.events.some(
    (event) => event.position_closed && event.date
  )
  const dayTrades = sameDayClosures(data.history.events)
  // Only day trades: no position ever went through a data-com.
  const onlyDayTrades =
    closed && trades.length > 0 && trades.every((t) => dayTrades.has(t.date!))
  return (
    <section className="grid min-w-0 gap-4" aria-label="Resumo da posição">
      <dl className="grid min-w-0 grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {closed ? (
          <>
            <Metric
              label="Total vendido"
              value={money(summary.net_sales)}
              detail={traded("sell", summary.net_sales)}
            />
            <Metric
              label="Valor investido"
              value={money(summary.net_purchases)}
              detail={traded("buy", summary.net_purchases)}
            />
          </>
        ) : (
          <>
            <Metric
              label="Valor atual"
              value={money(summary.market_value)}
              detail={
                <>
                  {quantityLabel} a {money(currentPrice, true)}
                </>
              }
            />
            <Metric
              label="Valor investido"
              value={money(summary.cost)}
              detail={
                <>
                  {quantityLabel}
                  {summary.average_price != null ? (
                    <> · PM {money(summary.average_price, true)}</>
                  ) : null}
                </>
              }
            />
          </>
        )}
        <Metric
          label="Resultado"
          value={
            <ResultChange
              amount={result}
              distributions={distributions}
              currency={data.currency}
            />
          }
          detail={detail}
        />
        <Metric
          label="Proventos"
          value={
            onlyDayTrades && !Number(distributions ?? 0) ? (
              <>
                <span aria-hidden="true">—</span>
                <span className="sr-only">
                  Sem proventos: compra e venda no mesmo pregão
                </span>
              </>
            ) : (
              money(distributions)
            )
          }
          detail={
            distributions != null &&
            Number(distributions) !== 0 &&
            invested > 0 ? (
              // Same period and base as the amount above and as the result.
              <>
                <Percent
                  ratio={String(Number(distributions) / invested)}
                  signed={false}
                />{" "}
                do valor investido
              </>
            ) : null
          }
        />
      </dl>
      {data.position?.sync.status === "error" ? (
        <p className="text-sm text-muted-foreground">
          Falha na atualização; os valores disponíveis usam os últimos dados
          salvos.
        </p>
      ) : null}
      {!data.position && !(closed && closedBySale) ? (
        <p className="text-sm text-muted-foreground">
          Este investimento não possui posição atual.
        </p>
      ) : null}
    </section>
  )
}
