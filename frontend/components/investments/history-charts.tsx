"use client"

import { memo, useId, useMemo, useState } from "react"
import { useHiddenValues, useMoney } from "@/components/shell/hidden-values"
import {
  CartesianGrid,
  Line,
  ComposedChart,
  Area,
  ReferenceDot,
  ReferenceLine,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"
import {
  InvestmentEventSymbol,
  InvestmentPriceMarker,
} from "@/components/investments/event-marker"
import { investmentPercent, quantityFormat } from "@/lib/investments/format"
import {
  BenchmarkKey,
  BenchmarkLegend,
  BenchmarkStatus,
  BenchmarkToggles,
  useBenchmarks,
} from "@/components/shared/benchmark-toggles"
import {
  BENCHMARKS,
  benchmarkChanges,
  benchmarkChartConfig,
  defaultBenchmarks,
  listLabels,
} from "@/lib/reports/benchmarks"
import { instrumentUnit } from "@/lib/investments/terminology"
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs"
import { ChartContainer } from "@/components/ui/chart"
import { ChartData } from "@/components/shared/chart-data"
import { useViewParam } from "@/hooks/use-view-param"
import {
  distributionPayment,
  distributionYield,
  eventLabel,
  sameDayClosures,
  historyDate,
  type InvestmentEvent,
  type HistoryPoint,
  type InvestmentHistory,
} from "@/lib/investments/history"

const markerLabels: Record<string, string> = {
  buy: "Compra",
  sell: "Venda",
  subscription: "Aplicação",
  contribution: "Aporte",
  redemption: "Resgate",
  come_cotas: "Come-cotas",
  coupon: "Cupom",
  installment: "Parcela",
  maturity: "Vencimento",
  distribution: "Provento",
  corporate: "Evento societário",
}
/** Funds and pension plans: a quota instead of a price. */
const isFund = (kind: string | null | undefined) =>
  kind === "FUND" || kind === "PENSION_FUND"
const CLOSED_TAIL_POINTS = 5
/** While the amounts are hidden, the money axis keeps its lines without values. */
const hiddenTick = () => ""
/** Y-axis ticks of the money charts. */
const compactMoney = (currency: string) => (value: number) =>
  new Intl.NumberFormat("pt-BR", {
    style: "currency",
    currency,
    notation: "compact",
    maximumFractionDigits: 2,
  }).format(value)
const chartKeyClass = "flex flex-wrap gap-x-4 gap-y-1 text-sm"
/** Tesouro Direto's payments: computed from the Treasury, like come-cotas. */
const BOND_PAYMENTS = ["coupon", "installment", "maturity"]
const markerType = (event: InvestmentEvent) =>
  event.trade_id ||
  event.type === "come_cotas" ||
  BOND_PAYMENTS.includes(event.type)
    ? event.type
    : event.status || (event.market_only && event.amount_per_share != null)
      ? "distribution"
      : "corporate"

/** Limitações exibidas junto aos gráficos; as demais ficam na página de detalhe. */
export const isChartLimitation = (item: string) =>
  /lacuna|base de ajuste|precisam ser revistos/i.test(item)

const CHART_VIEWS = ["price", "financial"] as const
type ChartView = (typeof CHART_VIEWS)[number]

const timestamp = (day: string) => new Date(`${day}T12:00:00Z`).getTime()
const YEAR_MS = 365 * 24 * 60 * 60 * 1000
/** Day and month for short periods; month and year ("nov. 2017") beyond a year. */
const axisDate = (data: { day: number }[]) => {
  const span = data.length ? data[data.length - 1].day - data[0].day : 0
  return (value: number) => {
    const date = new Date(value)
    if (span <= YEAR_MS)
      return date.toLocaleDateString("pt-BR", {
        day: "2-digit",
        month: "short",
        timeZone: "UTC",
      })
    const month = date.toLocaleDateString("pt-BR", {
      month: "short",
      timeZone: "UTC",
    })
    return `${month} ${date.getUTCFullYear()}`
  }
}

export function InvestmentChartTooltip({
  point,
  events,
  currency,
  financial = false,
  id,
  instrumentType,
  closed = false,
  comparison = [],
}: {
  point: {
    date: string
    price: number | null
    historical_close?: string | null
    cost: number | null
    market_value: number | null
    distributions?: number
    intraday: boolean
  }
  events: InvestmentEvent[]
  currency: string
  financial?: boolean
  id?: string
  instrumentType?: string | null
  /** The position was zeroed that day (a day trade does not count). */
  closed?: boolean
  /** Changes since the start of the chart: the price and the benchmarks shown. */
  comparison?: { label: string; change: number }[]
}) {
  const { investmentMoney } = useMoney()
  const money = (value: string | number | null | undefined, unit = false) =>
    value == null ? "Indisponível" : investmentMoney(value, currency, unit)
  const payments = new Map<string | null, InvestmentEvent[]>()
  if (
    !financial &&
    events.length > 1 &&
    events.every((event) => markerType(event) === "distribution")
  ) {
    for (const event of events) {
      const payment = distributionPayment(event)
      const group = payments.get(payment)
      if (group) group.push(event)
      else payments.set(payment, [event])
    }
  }
  const total = (event: InvestmentEvent) =>
    money(
      event.net_amount ?? event.calculated_gross_amount ?? event.gross_amount
    )
  const perUnit = (event: InvestmentEvent) =>
    money(event.adjusted_amount_per_share ?? event.amount_per_share, true)
  return (
    <div
      role="tooltip"
      id={id}
      className="pointer-events-none grid w-max max-w-[min(24rem,90vw)] gap-1 rounded-md bg-popover p-3 text-sm text-popover-foreground tabular-nums ring-1 ring-dialog-border"
    >
      <p className="font-medium">
        {historyDate(point.date)}
        {financial
          ? ` · ${money(point.historical_close)}`
          : ` · ${money(point.price, true)}`}
      </p>
      {closed ? <p className="font-medium">Posição zerada</p> : null}
      {comparison.length ? (
        <div className="text-muted-foreground">
          {comparison.map((item) => (
            <p key={item.label}>
              {item.label} desde o início do gráfico:{" "}
              {investmentPercent(item.change, 2, true)}
            </p>
          ))}
        </div>
      ) : null}
      {financial ? (
        <>
          <p>Valor investido: {money(point.cost)}</p>
          <p>Valor da posição: {money(point.market_value)}</p>
          {point.distributions ? (
            <p>Proventos acumulados: {money(point.distributions)}</p>
          ) : null}
        </>
      ) : payments.size ? (
        <table className="mt-1 text-right text-xs">
          <thead className="text-muted-foreground">
            <tr>
              <th className="text-left font-medium">Provento</th>
              <th className="px-2 font-medium">
                Por {instrumentUnit(instrumentType)}
              </th>
              <th className="font-medium">Total da posição</th>
            </tr>
          </thead>
          {Array.from(payments, ([payment, items]) => (
            <tbody key={payment ?? "undated"} className="border-t">
              {payment ? (
                <tr>
                  <th
                    scope="rowgroup"
                    colSpan={3}
                    className="pt-1 text-left font-medium text-muted-foreground"
                  >
                    {payment}
                  </th>
                </tr>
              ) : null}
              {items.map((event) => {
                const rate = distributionYield(event)
                return (
                  <tr key={event.id}>
                    <th
                      scope="row"
                      className="text-left leading-[17px] font-normal"
                    >
                      {eventLabel(event)} {rate ? `(${rate})` : null}
                    </th>
                    <td className="px-2">{perUnit(event)}</td>
                    <td>
                      {event.market_only ? "—" : total(event)}
                      {event.net_amount != null && Number(event.withholding) > 0
                        ? " líquido"
                        : null}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          ))}
        </table>
      ) : (
        <>
          {events.map((event) => (
            <div key={event.id} className="mt-1">
              {BOND_PAYMENTS.includes(event.type) ? (
                <p>
                  {eventLabel(event)}:{" "}
                  {quantityFormat.format(Number(event.quantity))}{" "}
                  {instrumentUnit(instrumentType, Number(event.quantity) !== 1)}{" "}
                  a {money(event.unit_price, true)} · {money(event.amount)}
                </p>
              ) : event.trade_id ? (
                <p>
                  {eventLabel(event)}:{" "}
                  {quantityFormat.format(
                    Number(event.adjusted_quantity ?? event.quantity)
                  )}{" "}
                  {instrumentUnit(
                    instrumentType,
                    Number(event.adjusted_quantity ?? event.quantity) !== 1
                  )}{" "}
                  a {money(event.adjusted_unit_price ?? event.unit_price, true)}
                </p>
              ) : event.type === "come_cotas" ? (
                <p>
                  {eventLabel(event)}:{" "}
                  {quantityFormat.format(Number(event.quantity))}{" "}
                  {instrumentUnit(instrumentType, Number(event.quantity) !== 1)}{" "}
                  · {money(event.amount)}
                </p>
              ) : event.status || markerType(event) === "distribution" ? (
                <>
                  <p>
                    {eventLabel(event)} por {instrumentUnit(instrumentType)}:{" "}
                    {perUnit(event)}
                    {distributionYield(event)
                      ? ` (${distributionYield(event)})`
                      : null}
                  </p>
                  {distributionPayment(event) ? (
                    <p>Data-ex · {distributionPayment(event)}</p>
                  ) : null}
                  {/* Without a position on the data-com, the amount per share says it all. */}
                  {event.market_only ? null : (
                    <p>
                      {event.net_amount != null && Number(event.withholding) > 0
                        ? "Total líquido da posição:"
                        : "Total da posição:"}{" "}
                      {total(event)}
                    </p>
                  )}
                </>
              ) : (
                <p>{eventLabel(event)}</p>
              )}
            </div>
          ))}
        </>
      )}
    </div>
  )
}

// About one point per pixel of a wide chart: years of sessions draw (and
// redraw on every hover) as fast as a few months.
const MAX_BUCKETS = 400

/** Indexes to draw: each bucket's lowest and highest price, plus the days
 * with events, gaps and the ends, so the shape and the markers survive. */
export function displayIndexes(
  prices: (number | null)[],
  keep: (index: number) => boolean
) {
  const size = Math.ceil(prices.length / MAX_BUCKETS)
  if (size <= 1) return prices.map((_, index) => index)
  const chosen = new Set<number>([0, prices.length - 1])
  for (let start = 0; start < prices.length; start += size) {
    let low = -1
    let high = -1
    for (
      let index = start;
      index < Math.min(start + size, prices.length);
      index++
    ) {
      const price = prices[index]
      if (keep(index) || price == null) chosen.add(index)
      if (price == null) continue
      if (low < 0 || price < prices[low]!) low = index
      if (high < 0 || price > prices[high]!) high = index
    }
    if (low >= 0) chosen.add(low)
    if (high >= 0) chosen.add(high)
  }
  return [...chosen].sort((a, b) => a - b)
}

export const InvestmentHistoryCharts = memo(function InvestmentHistoryCharts({
  history,
  currency,
  instrumentType,
  classification,
  label,
}: {
  history: InvestmentHistory
  currency: string
  instrumentType?: string | null
  /** A fund's CVM class ("Ações"): an equity fund opens with the Ibovespa. */
  classification?: string | null
  /** The main line in the legend: "Fundo" or the ticker. */
  label: string
}) {
  const { investmentMoney } = useMoney()
  const hiddenValues = useHiddenValues()
  const [tab, setTab] = useViewParam(CHART_VIEWS)
  const tooltipId = useId()
  const [hovered, setHovered] = useState<InvestmentEvent[] | null>(null)
  // Every day, for the data table; the chart draws a selection of them.
  const days = useMemo(() => {
    // Dividends received up to each day (cash_series is sorted by date).
    const cash = history.cash_series
    const result: (Omit<HistoryPoint, "price" | "cost" | "market_value"> & {
      day: number
      price: number | null
      cost: number | null
      market_value: number | null
      distributions: number
    })[] = []
    let next = 0
    let distributions = 0
    for (const point of history.points) {
      while (next < cash.length && cash[next].date <= point.date) {
        distributions = Number(cash[next].cumulative_distributions)
        next++
      }
      result.push({
        ...point,
        day: timestamp(point.date),
        price: point.price == null ? null : Number(point.price),
        cost: point.cost == null ? null : Number(point.cost),
        market_value:
          point.market_value == null ? null : Number(point.market_value),
        distributions,
      })
    }
    return result
  }, [history])
  const points = useMemo(() => {
    // Days that carry a marker or a change must stay drawn.
    const marked = new Set(
      history.events.map((event) => event.observation_date ?? event.date)
    )
    const changes = (index: number) =>
      index > 0 &&
      (days[index].quantity !== days[index - 1].quantity ||
        days[index].distributions !== days[index - 1].distributions)
    return displayIndexes(
      days.map((point) => point.price),
      (index) => marked.has(days[index].date) || changes(index)
    ).map((index) => days[index])
  }, [history, days])
  const hasDistributions = history.cash_series.length > 0
  // The benchmarks start at the first price drawn and follow their own change.
  const benchmarks = useBenchmarks(
    history.points[0]?.date,
    defaultBenchmarks(instrumentType, classification)
  )
  const { series } = benchmarks
  const comparisons = useMemo(() => {
    const first = points.find((point) => point.price != null)
    const days = points.map((point) => point.date)
    const lines = BENCHMARKS.map((item) => ({
      ...item,
      changes: first
        ? series(item.code) &&
          benchmarkChanges(series(item.code), days, first.date)
        : undefined,
    })).filter((item) => item.changes?.some((value) => value != null))
    const chart = points.map((point, index) => ({
      ...point,
      ...Object.fromEntries(
        lines.map((line) => {
          const change = line.changes![index]
          return [
            line.code,
            change == null || !first ? null : first.price! * (1 + change),
          ]
        })
      ),
    }))
    const byDate = new Map(
      points.map((point, index) => [
        point.date,
        [
          ...(first && point.price != null && lines.length
            ? [
                {
                  label: isFund(instrumentType) ? "Cota" : "Preço",
                  change: point.price / first.price! - 1,
                },
              ]
            : []),
          ...lines.flatMap((line) =>
            line.changes![index] == null
              ? []
              : [{ label: line.label, change: line.changes![index]! }]
          ),
        ],
      ])
    )
    return { lines, chart, byDate }
  }, [points, series, instrumentType])
  // Indexes with distributions reinvested: the price drawn has none.
  const reinvesting = comparisons.lines.filter((line) => line.reinvests)
  const groups = useMemo(() => {
    const result = new Map<string, InvestmentEvent[]>()
    for (const event of history.events) {
      const day = event.observation_date ?? event.date
      // A possible missing event has no value to plot.
      if (!day || event.type === "distribution_gap") continue
      const point = points.find((p) => p.date === day && p.price != null)
      if (!point) continue
      result.set(day, [...(result.get(day) ?? []), event])
    }
    return result
  }, [history.events, points])
  const closedDates = useMemo(() => {
    // A day trade held nothing: no "Posição zerada" to mark.
    const dayTrades = sameDayClosures(history.events)
    return [
      ...new Set(
        history.events
          .filter((event) => event.position_closed && event.date)
          .map((event) => event.date!)
          .filter((day) => !dayTrades.has(day))
      ),
    ]
  }, [history.events])
  // Posição ainda zerada: a evolução financeira termina alguns pregões depois.
  const financialPoints = useMemo(() => {
    const lastClosed = [...closedDates].sort().at(-1)
    if (!lastClosed) return points
    const index = points.findIndex((point) => point.date >= lastClosed)
    if (index < 0) return points
    const after = points.slice(index + 1)
    // Titles on the curve have no quantity: their value says they are held.
    const held = (point: (typeof points)[number]) =>
      point.quantity != null
        ? Number(point.quantity) !== 0
        : Number(point.market_value ?? 0) !== 0
    if (after.some(held)) return points
    return points.slice(0, index + 1 + CLOSED_TAIL_POINTS)
  }, [points, closedDates])
  // The label goes on the side with room, on the axis of each chart: the
  // financial one ends a few sessions after the closing, so there it goes left.
  const closureMarkers = (chartPoints: typeof points) => {
    const middle =
      chartPoints.length > 0
        ? (chartPoints[0].day + chartPoints[chartPoints.length - 1].day) / 2
        : 0
    return closedDates.map((day) => (
      <ReferenceLine
        key={`closed:${day}`}
        x={timestamp(day)}
        stroke="var(--foreground)"
        strokeDasharray="3 3"
        label={{
          value: "Posição zerada",
          position:
            timestamp(day) < middle ? "insideTopLeft" : "insideTopRight",
          fill: "var(--foreground)",
          fontSize: 12,
        }}
      />
    ))
  }
  const tooltip = ({
    active,
    payload,
  }: {
    active?: boolean
    payload?: readonly { payload?: (typeof points)[number] }[]
  }) => {
    const point = payload?.[0]?.payload
    if (!active && !hovered) return null
    const selected = hovered?.[0]
      ? points.find(
          (p) => p.date === (hovered[0].observation_date ?? hovered[0].date)
        )
      : point
    if (!selected) return null
    return (
      <InvestmentChartTooltip
        point={selected}
        events={history.events.filter((event) =>
          event.position_closed
            ? event.date === selected.date
            : (event.observation_date ?? event.date) === selected.date
        )}
        currency={currency}
        financial={tab === "financial"}
        id={tooltipId}
        instrumentType={instrumentType}
        closed={closedDates.includes(selected.date)}
        comparison={
          tab === "price" ? comparisons.byDate.get(selected.date) : undefined
        }
      />
    )
  }

  const priceAvailable = points.some((point) => point.price != null)
  const markerTypes = Object.keys(markerLabels).filter((type) =>
    [...groups.values()].some((events) =>
      events.some((event) => markerType(event) === type)
    )
  )
  const fund = isFund(instrumentType)
  const closedText = closedDates.length
    ? `Posição zerada em ${listLabels([...closedDates].sort().map((day) => historyDate(day)))}.`
    : ""
  const span = (from?: { date: string }, to?: { date: string }) =>
    from && to ? ` de ${historyDate(from.date)} a ${historyDate(to.date)}` : ""
  // What the line shows, for who does not see it: percentages only, so
  // there is nothing here to hide with the amounts.
  const lastPriced = points.findLast((point) => point.price != null)
  const firstPriced = points.find((point) => point.price != null)
  const priceName = `Gráfico ${fund ? "da cota" : "do preço"} e dos eventos, em ${currency},${span(firstPriced, lastPriced)}`
  const priceSummary = [
    firstPriced?.price && lastPriced?.price
      ? `${fund ? "Cota" : "Preço"}: ${investmentPercent(lastPriced.price / firstPriced.price - 1, 2, true)} no período.`
      : "",
    ...comparisons.lines.flatMap((line) => {
      const change = line.changes!.findLast((value) => value != null)
      return change == null
        ? []
        : [`${line.label}: ${investmentPercent(change, 2, true)}.`]
    }),
    closedText,
  ]
    .filter(Boolean)
    .join(" ")
  const financialEnd = financialPoints.at(-1)
  const financialName = `Gráfico da evolução financeira, em ${currency},${span(financialPoints[0], financialEnd)}`
  const amount = (value: number | null | undefined, unit = false) =>
    value == null ? "Indisponível" : investmentMoney(value, currency, unit)
  const financialSummary = [
    hiddenValues
      ? "Valores ocultos."
      : financialEnd
        ? `No último dia: valor da posição ${amount(financialEnd.market_value)}, valor investido ${amount(financialEnd.cost)}${hasDistributions ? `, proventos acumulados ${amount(financialEnd.distributions)}` : ""}.`
        : "",
    closedText,
  ]
    .filter(Boolean)
    .join(" ")
  const dayNote = (point: (typeof days)[number]) =>
    [
      point.intraday && "Intradiário",
      closedDates.includes(point.date) && "Posição zerada",
    ]
      .filter(Boolean)
      .join(" · ") || null
  // The days of the price table, with each index's change and the events.
  const priceRows = () => {
    const first = days.find((point) => point.price != null)
    const dates = days.map((point) => point.date)
    const changes = comparisons.lines.map((line) =>
      first ? benchmarkChanges(series(line.code), dates, first.date) : null
    )
    const events = new Map<string, string[]>()
    for (const event of history.events) {
      const day = event.observation_date ?? event.date
      if (day) events.set(day, [...(events.get(day) ?? []), eventLabel(event)])
    }
    return days.map((point, index) => ({
      ...point,
      changes: changes.map((change) => change?.[index] ?? null),
      events: events.get(point.date)?.join(", ") ?? "",
    }))
  }
  return (
    <Tabs
      value={tab}
      onValueChange={(value) => {
        setHovered(null)
        setTab(value as ChartView)
      }}
    >
      <div className="flex min-h-8 flex-wrap items-center justify-between gap-3">
        <TabsList
          aria-label="Visualizar evolução do investimento"
          className="max-w-full"
        >
          <TabsTrigger value="price">
            {isFund(instrumentType) ? "Cota e eventos" : "Preço e eventos"}
          </TabsTrigger>
          <TabsTrigger value="financial">Evolução financeira</TabsTrigger>
        </TabsList>
        {tab === "price" && priceAvailable ? (
          <BenchmarkToggles benchmarks={benchmarks} />
        ) : null}
      </div>
      <TabsContent value="price" className="mt-3">
        <div className="grid min-w-0 gap-4">
          {priceAvailable ? (
            <figure
              className="relative grid min-w-0 gap-3"
              onMouseLeave={() => setHovered(null)}
              onPointerMove={(event) => {
                if (
                  event.target instanceof Element &&
                  !event.target.closest('[role="button"]')
                )
                  setHovered(null)
              }}
            >
              <p id={`${tooltipId}-price`} className="sr-only">
                {priceSummary}
              </p>
              <ChartContainer
                className="aspect-auto h-64 w-full sm:h-72"
                config={{
                  price: {
                    label: isFund(instrumentType) ? "Cota" : "Preço",
                    color: "var(--chart-5)",
                  },
                  ...benchmarkChartConfig(),
                }}
              >
                <ComposedChart
                  data={comparisons.chart}
                  accessibilityLayer
                  aria-label={priceName}
                  aria-describedby={`${tooltipId}-price`}
                  margin={{ left: 0, right: 20, top: 12, bottom: 4 }}
                >
                  <CartesianGrid
                    vertical={false}
                    stroke="var(--border)"
                    strokeDasharray="3 5"
                  />
                  <XAxis
                    dataKey="day"
                    type="number"
                    domain={["dataMin", "dataMax"]}
                    scale="time"
                    tickFormatter={axisDate(points)}
                    minTickGap={48}
                    tickLine={false}
                    axisLine={false}
                  />
                  <YAxis
                    tickFormatter={
                      hiddenValues ? hiddenTick : compactMoney(currency)
                    }
                    tickLine={false}
                    axisLine={false}
                    width={72}
                    tick={{ textAnchor: "start", x: 0 }}
                    tickCount={4}
                    domain={["auto", "auto"]}
                  />
                  <Tooltip
                    content={tooltip}
                    active={hovered ? true : undefined}
                  />
                  {comparisons.lines.map((line) => (
                    <Line
                      key={line.code}
                      dataKey={line.code}
                      type="linear"
                      stroke={line.color}
                      strokeDasharray={line.dash}
                      strokeWidth={1.5}
                      dot={false}
                      activeDot={false}
                      connectNulls={false}
                      isAnimationActive={false}
                    />
                  ))}
                  {/* Só a linha: o eixo de preço não começa em zero. */}
                  <Line
                    dataKey="price"
                    type="linear"
                    stroke="var(--chart-5)"
                    strokeWidth={2}
                    dot={points.filter((p) => p.price != null).length === 1}
                    activeDot={{ r: 4 }}
                    connectNulls={false}
                    isAnimationActive={false}
                  />
                  {[...groups].flatMap(([day, events]) => {
                    const types = [...new Set(events.map(markerType))]
                    return types.map((type) => {
                      const members = events.filter(
                        (e) => markerType(e) === type
                      )
                      return (
                        <ReferenceDot
                          key={`${day}:${type}`}
                          x={timestamp(day)}
                          y={
                            points.find((p) => p.date === day)?.price ??
                            undefined
                          }
                          shape={(props: { cx?: number; cy?: number }) => (
                            <InvestmentPriceMarker
                              {...props}
                              type={type}
                              count={members.length}
                              tabIndex={0}
                              role="button"
                              aria-describedby={
                                hovered?.[0]?.id === members[0]?.id
                                  ? tooltipId
                                  : undefined
                              }
                              aria-label={`${historyDate(day)}: ${members.map((e) => eventLabel(e)).join(", ")}. Consultar eventos.`}
                              className="group cursor-pointer outline-none"
                              onMouseEnter={() => setHovered(members)}
                              onMouseLeave={() => setHovered(null)}
                              onFocus={() => setHovered(members)}
                              onBlur={() => setHovered(null)}
                              onClick={(event) => {
                                event.stopPropagation()
                                event.currentTarget.focus()
                                setHovered(members)
                              }}
                              onKeyDown={(event) => {
                                if (event.key === "Escape") setHovered(null)
                                if (
                                  event.key === "Enter" ||
                                  event.key === " "
                                ) {
                                  event.preventDefault()
                                  event.stopPropagation()
                                  setHovered(members)
                                }
                              }}
                            />
                          )}
                        />
                      )
                    })
                  })}
                  {closureMarkers(points)}
                </ComposedChart>
              </ChartContainer>
              <BenchmarkStatus
                benchmarks={benchmarks}
                until={history.points.at(-1)?.date}
              />
              <figcaption className="grid gap-2">
                <BenchmarkLegend label={label} lines={comparisons.lines}>
                  {markerTypes.map((type) => (
                    <li key={type} className="flex items-center gap-1.5">
                      <svg
                        viewBox="-12 -12 24 24"
                        className="size-4 shrink-0"
                        aria-hidden="true"
                      >
                        <InvestmentEventSymbol type={type} />
                      </svg>
                      {markerLabels[type]}
                    </li>
                  ))}
                </BenchmarkLegend>
                {!isFund(instrumentType) && reinvesting.length ? (
                  <p className="text-sm text-muted-foreground">
                    {`O preço não inclui os proventos, que ${listLabels(reinvesting.map((line) => line.label))} ${reinvesting.length > 1 ? "reinvestem" : "reinveste"}: a comparação favorece o índice em papéis que pagam muito.`}
                  </p>
                ) : null}
              </figcaption>
            </figure>
          ) : (
            <p className="text-sm text-muted-foreground">
              {isFund(instrumentType)
                ? history.sync_status === "syncing" ||
                  history.sync_status === "pending"
                  ? "Aguardando a importação das cotas da CVM."
                  : "Cotas da CVM indisponíveis. As movimentações continuam acessíveis abaixo."
                : history.sync_status === "syncing" ||
                    history.sync_status === "pending"
                  ? "Aguardando a importação do histórico de preços."
                  : "Histórico de preços indisponível. As operações e os recebimentos continuam acessíveis abaixo."}
            </p>
          )}
          {priceAvailable && history.points.some((point) => point.gap) ? (
            <p className="text-sm text-muted-foreground">
              {isFund(instrumentType)
                ? "Há lacunas nas cotas da CVM. Os trechos sem cota permanecem interrompidos."
                : "Há lacunas no histórico de preços. Os trechos sem cotação permanecem interrompidos."}
            </p>
          ) : null}
          {priceAvailable ? (
            <ChartData
              of={fund ? "da cota" : "do preço"}
              caption={
                fund
                  ? `Cota da CVM por dia, em ${currency}, do mais recente ao mais antigo. Índices: variação desde o início do gráfico.`
                  : `Preço por dia, em ${currency} e na unidade atual, do mais recente ao mais antigo. Índices: variação desde o início do gráfico.`
              }
              rows={priceRows}
              note={dayNote}
              columns={[
                {
                  label: `${fund ? "Cota" : "Preço"} (${currency})`,
                  value: (row) => amount(row.price, true),
                },
                ...comparisons.lines.map((line, index) => ({
                  label: line.label,
                  value: (row: ReturnType<typeof priceRows>[number]) =>
                    row.changes[index] == null
                      ? "Indisponível"
                      : investmentPercent(row.changes[index], 2, true),
                })),
                {
                  label: "Eventos",
                  value: (row) =>
                    row.events || <span className="sr-only">Sem eventos</span>,
                },
              ]}
            />
          ) : null}
        </div>
      </TabsContent>
      <TabsContent value="financial" className="mt-3">
        <div className="grid min-w-0 gap-4">
          {points.some((point) => point.cost != null) ? (
            <figure className="grid min-w-0 gap-3">
              <p id={`${tooltipId}-financial`} className="sr-only">
                {financialSummary}
              </p>
              <ChartContainer
                className="aspect-auto h-64 w-full sm:h-72"
                config={{
                  cost: {
                    label: "Valor investido",
                    color: "var(--chart-3)",
                  },
                  market_value: {
                    label: "Valor da posição",
                    color: "var(--chart-5)",
                  },
                  distributions: {
                    label: "Proventos acumulados",
                    color: "var(--chart-4)",
                  },
                }}
              >
                <ComposedChart
                  data={financialPoints}
                  accessibilityLayer
                  aria-label={financialName}
                  aria-describedby={`${tooltipId}-financial`}
                  margin={{ left: 0, right: 20, top: 12, bottom: 4 }}
                >
                  <CartesianGrid
                    vertical={false}
                    stroke="var(--border)"
                    strokeDasharray="3 5"
                  />
                  <XAxis
                    dataKey="day"
                    type="number"
                    domain={["dataMin", "dataMax"]}
                    scale="time"
                    tickFormatter={axisDate(financialPoints)}
                    minTickGap={48}
                    tickLine={false}
                    axisLine={false}
                  />
                  <YAxis
                    tickFormatter={
                      hiddenValues ? hiddenTick : compactMoney(currency)
                    }
                    tickLine={false}
                    axisLine={false}
                    width={72}
                    tick={{ textAnchor: "start", x: 0 }}
                    tickCount={4}
                  />
                  <Tooltip content={tooltip} />
                  <Line
                    dataKey="cost"
                    type="stepAfter"
                    stroke="var(--chart-3)"
                    strokeDasharray="5 4"
                    strokeWidth={2}
                    dot={points.length === 1}
                    connectNulls={false}
                    isAnimationActive={false}
                  />
                  <Area
                    fill="var(--chart-5)"
                    fillOpacity={0.04}
                    dataKey="market_value"
                    type="linear"
                    stroke="var(--chart-5)"
                    strokeWidth={2}
                    dot={points.length === 1}
                    connectNulls={false}
                    isAnimationActive={false}
                  />
                  {hasDistributions ? (
                    <Area
                      dataKey="distributions"
                      type="stepAfter"
                      fill="var(--chart-2)"
                      fillOpacity={0.35}
                      stroke="var(--chart-4)"
                      strokeWidth={1.5}
                      dot={false}
                      isAnimationActive={false}
                    />
                  ) : null}
                  {closureMarkers(financialPoints)}
                </ComposedChart>
              </ChartContainer>
              <figcaption>
                <ul className={chartKeyClass}>
                  <li className="flex items-center gap-1.5">
                    <BenchmarkKey color="var(--chart-5)" />
                    Valor da posição
                  </li>
                  <li className="flex items-center gap-1.5">
                    <BenchmarkKey color="var(--chart-3)" dash="5 4" />
                    Valor investido
                  </li>
                  {hasDistributions ? (
                    <li className="flex items-center gap-1.5">
                      <svg
                        viewBox="0 0 24 16"
                        className="shrink-0"
                        style={{ width: 24, height: 16 }}
                        aria-hidden="true"
                      >
                        <rect
                          x="1"
                          y="4"
                          width="22"
                          height="8"
                          fill="var(--chart-2)"
                          fillOpacity={0.35}
                          stroke="var(--chart-4)"
                          strokeWidth={1.5}
                        />
                      </svg>
                      Proventos acumulados
                    </li>
                  ) : null}
                </ul>
              </figcaption>
            </figure>
          ) : (
            <p className="text-sm text-muted-foreground">
              Não há operações ativas para reconstruir a posição.
            </p>
          )}
          {points.some((point) => point.cost != null) ? (
            <ChartData
              of="da evolução financeira"
              caption={
                fund
                  ? `Posição por dia, em ${currency}, do mais recente ao mais antigo: cotas depois do come-cotas e valor bruto.`
                  : `Posição por dia, em ${currency}, do mais recente ao mais antigo. Valor da posição na unidade de cada data.`
              }
              rows={() =>
                days.filter((point) => point.date <= (financialEnd?.date ?? ""))
              }
              note={dayNote}
              columns={[
                {
                  label: "Quantidade",
                  value: (row) =>
                    row.quantity == null
                      ? "Indisponível"
                      : quantityFormat.format(Number(row.quantity)),
                },
                {
                  label: `Valor investido (${currency})`,
                  value: (row) => amount(row.cost),
                },
                {
                  label: `Valor da posição (${currency})`,
                  value: (row) => amount(row.market_value),
                },
                ...(hasDistributions
                  ? [
                      {
                        label: `Proventos acumulados (${currency})`,
                        value: (row: (typeof days)[number]) =>
                          amount(row.distributions),
                      },
                    ]
                  : []),
              ]}
            />
          ) : null}
        </div>
      </TabsContent>
      {history.limitations.filter(isChartLimitation).map((item) => (
        <p key={item} role="status" className="text-sm text-muted-foreground">
          {item}
        </p>
      ))}
    </Tabs>
  )
})
