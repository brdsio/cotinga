"use client"

import { useId } from "react"
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"
import { Figure, Percent } from "@/components/shared/figure"
import { ChartContainer } from "@/components/ui/chart"
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import {
  FULL_DIGITS,
  SHORT_DIGITS,
  investmentPercent,
} from "@/lib/investments/format"
import { historyDate } from "@/lib/investments/history"
import { listLabels } from "@/lib/reports/benchmarks"
import { returnAxis } from "@/lib/reports/portfolio-evolution"
import { type YearReturns } from "@/lib/reports/portfolio-risk"

export type RiskChartPoint = {
  day: number
  date: string
  drawdown: number
  volatility: number | null
  sharpe: number | null
}

export type Metric = "drawdown" | "volatility" | "sharpe"

const sharpeFormat = (digits: number) =>
  new Intl.NumberFormat("pt-BR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    signDisplay: "exceptZero",
  })

function format(metric: Metric, value: number, digits: number) {
  return metric === "sharpe"
    ? sharpeFormat(digits).format(value).replace(/^-/, "−")
    : investmentPercent(value, digits, metric === "drawdown")
}

function RiskTooltip({
  active,
  payload,
  metric,
  name,
}: {
  active?: boolean
  payload?: { payload: RiskChartPoint }[]
  metric: Metric
  /** Not `label`: Recharts passes the x value (a timestamp) under it. */
  name: string
}) {
  const point = active ? payload?.[0]?.payload : undefined
  const value = point?.[metric]
  if (!point || value == null) return null
  return (
    <div
      role="tooltip"
      className="pointer-events-none grid w-max gap-1 rounded-md bg-popover p-3 text-sm text-popover-foreground tabular-nums ring-1 ring-dialog-border"
    >
      <p className="font-medium">{historyDate(point.date)}</p>
      <p>
        {name}: {format(metric, value, 2)}
      </p>
    </div>
  )
}

/** A chart of the risk row, under its own heading. */
export function RiskChart({
  points,
  metric,
  tickFormatter,
}: {
  points: RiskChartPoint[]
  metric: Metric
  tickFormatter: (value: number) => string
}) {
  const id = useId()
  const { title, note } = RISK_NOTES[metric]
  const values = points
    .map((point) => point[metric])
    .filter((value): value is number => value != null)
  // Percentages get round steps through 0%; the Sharpe, the chart's own.
  const axis =
    metric === "sharpe" ? null : returnAxis(values.map((value) => 1 + value))
  const last = points.findLast((point) => point[metric] != null)
  const first = points.find((point) => point[metric] != null)
  const summary =
    first && last
      ? [
          `Último: ${format(metric, last[metric]!, 2)}`,
          `menor: ${format(metric, Math.min(...values), 2)}`,
          `maior: ${format(metric, Math.max(...values), 2)}`,
        ].join("; ")
      : ""
  return (
    <section aria-labelledby={id} className="grid min-w-0 content-start gap-3">
      <h2 id={id} className="text-base font-medium">
        {title}
      </h2>
      <figure className="grid min-w-0 gap-3">
        <p id={`${id}-summary`} className="sr-only">
          {summary}
        </p>
        <ChartContainer
          className="aspect-auto h-56 w-full"
          config={{ [metric]: { label: title, color: "var(--chart-5)" } }}
        >
          <ComposedChart
            data={points}
            accessibilityLayer
            aria-label={`Gráfico de ${title}${metric === "sharpe" ? "" : ", em %"}${first && last ? `, de ${historyDate(first.date)} a ${historyDate(last.date)}` : ""}`}
            aria-describedby={`${id}-summary`}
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
              tickFormatter={tickFormatter}
              minTickGap={40}
              tickLine={false}
              axisLine={false}
            />
            <YAxis
              tickFormatter={(value: number) =>
                axis
                  ? investmentPercent(value, axis.digits, metric === "drawdown")
                  : format(metric, value, 1)
              }
              domain={axis ? axis.domain.map((value) => value - 1) : undefined}
              ticks={axis ? axis.ticks.map((value) => value - 1) : undefined}
              tickCount={axis ? undefined : 4}
              tickLine={false}
              axisLine={false}
              width={72}
              tick={{ textAnchor: "start", x: 0 }}
            />
            <Tooltip content={<RiskTooltip metric={metric} name={title} />} />
            {metric === "sharpe" ? (
              <ReferenceLine y={0} stroke="var(--muted-foreground)" />
            ) : null}
            {metric === "drawdown" ? (
              <Area
                dataKey={metric}
                type="linear"
                fill="var(--chart-5)"
                fillOpacity={0.08}
                stroke="var(--chart-5)"
                strokeWidth={1.5}
                dot={false}
                isAnimationActive={false}
              />
            ) : (
              <Line
                dataKey={metric}
                type="linear"
                stroke="var(--chart-5)"
                strokeWidth={1.5}
                dot={false}
                connectNulls={false}
                isAnimationActive={false}
              />
            )}
          </ComposedChart>
        </ChartContainer>
        {note ? (
          <figcaption className="text-sm text-muted-foreground">
            {note}
          </figcaption>
        ) : null}
      </figure>
    </section>
  )
}

/** Each risk chart's title and, when it has one, the note under it. */
export const RISK_NOTES: Record<Metric, { title: string; note?: string }> = {
  drawdown: {
    title: "Drawdown",
    note: "Queda da cota desde o maior valor anterior a cada dia, desde o início.",
  },
  // 252 sessions read as a year. Standard deviation of the daily returns,
  // annualized.
  volatility: { title: "Volatilidade em 1 ano" },
  // The year's return above the CDI, over the volatility.
  sharpe: { title: "Sharpe em 1 ano" },
}

export const MONTHS = [
  "Jan",
  "Fev",
  "Mar",
  "Abr",
  "Mai",
  "Jun",
  "Jul",
  "Ago",
  "Set",
  "Out",
  "Nov",
  "Dez",
]

export type MonthlyComparison = {
  code: string
  label: string
  /** By year: the twelve months, the year and since the start. */
  values: Map<number, (number | null)[]>
}

function Empty() {
  return (
    <>
      <span aria-hidden="true">—</span>
      <span className="sr-only">Sem dados</span>
    </>
  )
}

/** A difference in percentage points: "+1,2", the unit in the row's label. */
function Points({ value }: { value: number }) {
  const text = (digits: number) =>
    investmentPercent(value, digits, true).replace("%", "")
  return (
    <Figure
      short={text(SHORT_DIGITS)}
      full={`${text(FULL_DIGITS)} pontos percentuais`}
    />
  )
}

function Value({
  value,
  difference,
}: {
  value: number | null
  /** In percentage points: a plain difference ("vs. Ibovespa"). */
  difference: boolean
}) {
  if (value == null) return <Empty />
  return difference ? <Points value={value} /> : <Percent ratio={value} />
}

/** "CDI +" for the CDI, as the market quotes it; "vs. Ibovespa" for the others. */
const comparisonLabel = (item: MonthlyComparison) =>
  item.code === "cdi" ? "CDI +" : `vs. ${item.label}`

/** Returns month by month, by year and since the start, latest year first. */
export function MonthlyReturnsTable({
  years,
  comparisons,
}: {
  years: YearReturns[]
  comparisons: MonthlyComparison[]
}) {
  const others = comparisons.filter((item) => item.code !== "cdi")
  const cells = (row: YearReturns | undefined) =>
    row ? [...row.months, row.total, row.cumulative] : Array(14).fill(null)
  return (
    <section aria-labelledby="monthly-title" className="grid min-w-0 gap-4">
      <h2 id="monthly-title" className="text-lg font-medium">
        Rentabilidade mensal
      </h2>
      <Table>
        <TableCaption className="sr-only">
          Rentabilidade da cota mês a mês, no ano e acumulada desde o início,
          por ano
          {comparisons.length
            ? `, com ${comparisons
                .map((item) => `o excesso sobre o ${item.label}`)
                .join(", ")}`
            : ""}
          .
        </TableCaption>
        <TableHeader>
          <TableRow>
            <TableHead scope="col" className="pl-0">
              Ano
            </TableHead>
            {[...MONTHS, "No ano", "Acumulado"].map((label) => (
              <TableHead scope="col" key={label} className="px-1.5 text-right">
                {label}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        {years.map((year) => {
          const rows = [
            {
              key: "quota",
              label: String(year.year),
              difference: false,
              values: cells(year),
            },
            ...comparisons.map((item) => {
              return {
                key: item.code,
                label: comparisonLabel(item),
                // "CDI +" is a return (%); "vs." a difference (p.p.).
                difference: item.code !== "cdi",
                values: item.values.get(year.year) ?? cells(undefined),
              }
            }),
          ]
          return (
            <TableBody key={year.year} className="border-b last:border-0">
              {rows.map((row, index) => (
                <TableRow
                  key={row.key}
                  className={index < rows.length - 1 ? "border-0" : undefined}
                >
                  <TableHead
                    scope="row"
                    className={
                      index
                        ? "h-auto min-w-24 py-1.5 pl-0 font-normal whitespace-normal text-muted-foreground"
                        : "pl-0 font-medium"
                    }
                  >
                    {row.label}
                  </TableHead>
                  {row.values.map((value, column) => (
                    <TableCell
                      key={column}
                      className={`px-1.5 text-right tabular-nums ${index ? "py-1.5 text-muted-foreground" : ""}`}
                    >
                      <Value value={value} difference={row.difference} />
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          )
        })}
      </Table>
      {others.length ? (
        <p className="text-sm text-muted-foreground">
          {listLabels(others.map(comparisonLabel))}{" "}
          {others.length > 1 ? "são" : "é"} a diferença para o índice, em pontos
          percentuais.
        </p>
      ) : null}
    </section>
  )
}
