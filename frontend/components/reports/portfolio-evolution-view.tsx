"use client"

import { useEffect, useMemo, useState } from "react"
import { CalendarIcon } from "lucide-react"
import { Calendar } from "@/components/ui/calendar"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { useHiddenValues, useMoney } from "@/components/shell/hidden-values"
import Link from "next/link"
import { useRouter } from "next/navigation"
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"
import { useInvestmentNavigation } from "@/components/shell/investment-navigation"
import { PageHeader } from "@/components/shared/page-header"
import { MetricGrid } from "@/components/shared/metric-grid"
import { Change, Money, Percent, MoneyText } from "@/components/shared/figure"
import { Button } from "@/components/ui/button"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { ChartContainer } from "@/components/ui/chart"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty"
import {
  BenchmarkKey,
  BenchmarkLegend,
  BenchmarkStatus,
  BenchmarkToggles,
  useBenchmarks,
} from "@/components/shared/benchmark-toggles"
import {
  BENCHMARKS,
  DEFAULT_BENCHMARKS,
  benchmarkChanges,
  benchmarkChartConfig,
  listLabels,
  type BenchmarkCode,
  type Benchmarks,
} from "@/lib/reports/benchmarks"
import { ChartData, type ChartDataColumn } from "@/components/shared/chart-data"
import type { PortfolioItem } from "@/lib/api"
import { investmentPercent } from "@/lib/investments/format"
import { historyDate } from "@/lib/investments/history"
import {
  DEFAULT_PRESET,
  DEFAULT_VIEW,
  PRESETS,
  VIEWS,
  monthlyFlows,
  periodSummary,
  presetRange,
  rangePoints,
  returnAxis,
  type DateRange,
  type EvolutionPoint,
  type PortfolioEvolution,
  type Selection,
  type View,
} from "@/lib/reports/portfolio-evolution"
import { MonthlyFlowsTable } from "@/components/reports/monthly-flows-table"
import {
  MonthlyReturnsTable,
  RiskChart,
  type MonthlyComparison,
} from "@/components/reports/portfolio-risk"
import {
  compareYears,
  hasRollingWindow,
  monthlyReturns,
  riskSeries,
} from "@/lib/reports/portfolio-risk"

const BRL = "BRL"
const YEAR_MS = 365 * 24 * 60 * 60 * 1000
const timestamp = (day: string) => new Date(`${day}T12:00:00Z`).getTime()
/** While the amounts are hidden, the money axis keeps its lines without values. */
const hiddenTick = () => ""
const compactMoney = (value: number) =>
  new Intl.NumberFormat("pt-BR", {
    style: "currency",
    currency: BRL,
    notation: "compact",
    maximumFractionDigits: 2,
  }).format(value)
const quotaFormat = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 4,
  maximumFractionDigits: 4,
})

/** Day and month for a year or less; month and year beyond. */
function axisDate(points: { day: number }[]) {
  const span = points.length ? points[points.length - 1].day - points[0].day : 0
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

export function evolutionHref(
  portfolioId: number | undefined,
  selection: Selection,
  view: View = DEFAULT_VIEW
): string {
  const query = new URLSearchParams()
  if (portfolioId) query.set("portfolio_id", String(portfolioId))
  if (view !== DEFAULT_VIEW) query.set("view", view)
  if ("range" in selection) {
    query.set("period", "custom")
    query.set("from", selection.range.from)
    query.set("to", selection.range.to)
  } else if (selection.preset !== DEFAULT_PRESET)
    query.set("period", selection.preset)
  return `/evolution${query.size ? `?${query}` : ""}`
}

type ChartPoint = {
  day: number
  date: string
  /**
   * New money in the investments: purchases minus sales and distributions.
   * The profit of a sale reinvested is not new money, so it stays out.
   */
  applied: number
  market_value: number
  /** The result from the start of the period to this day. */
  result: number
  /** Rebased to 1 at the start of the period. */
  quota: number
  source: EvolutionPoint
} & Partial<Record<BenchmarkCode, number | null>> // Shown, rebased like the quota.

function EvolutionTooltip({
  active,
  payload,
  quota,
}: {
  active?: boolean
  payload?: { payload: ChartPoint }[]
  quota: boolean
}) {
  const { investmentChange, investmentMoney } = useMoney()
  const point = active ? payload?.[0]?.payload : undefined
  if (!point) return null
  const money = (value: string) => investmentMoney(value, BRL)
  const flows = [
    ["Compras no dia", point.source.purchases],
    ["Vendas no dia", point.source.sales],
    ["Proventos no dia", point.source.distributions],
    ["Come-cotas no dia", point.source.taxes ?? "0"],
    ["Imposto do resgate", point.source.redemption_taxes ?? "0"],
  ].filter(([, value]) => Number(value) !== 0)
  return (
    <div
      role="tooltip"
      className="pointer-events-none grid w-max max-w-xs gap-1 rounded-md bg-popover p-3 text-sm text-popover-foreground tabular-nums ring-1 ring-dialog-border"
    >
      <p className="font-medium">{historyDate(point.date)}</p>
      {quota ? (
        <>
          <p>Cota: {quotaFormat.format(point.quota)}</p>
          <p>
            Variação no período: {investmentPercent(point.quota - 1, 2, true)}
          </p>
          {BENCHMARKS.map(({ code, label }) =>
            point[code] == null ? null : (
              <p key={code}>
                {label} no período:{" "}
                {investmentPercent(point[code]! - 1, 2, true)}
              </p>
            )
          )}
        </>
      ) : (
        <>
          <p>Valor da posição: {money(point.source.market_value)}</p>
          <p>Aportado líquido: {money(point.source.applied)}</p>
          <p>
            Resultado no período:{" "}
            {investmentChange(String(point.result), null, BRL)}
          </p>
        </>
      )}
      {flows.map(([label, value]) => (
        <p key={label} className="text-muted-foreground">
          {label}: {money(value)}
        </p>
      ))}
    </div>
  )
}

/** "de 30/11/2026 a 31/12/2026": a chosen period in a sentence. */
const rangeName = (range: DateRange) =>
  `de ${historyDate(range.from)} a ${historyDate(range.to)}`

const dayOf = (value: string) => new Date(`${value}T12:00:00`)
const isoOf = (day: Date) => day.toLocaleDateString("en-CA")
/** The first month a two-month calendar shows for `to` to be on the right. */
const monthBefore = (value: string) => {
  const day = dayOf(value)
  return new Date(day.getFullYear(), day.getMonth() - 1, 1, 12)
}

/**
 * The period, as its first and last day. It opens the ready-made periods
 * and a two-month calendar: the first click marks the first day, the
 * second the last (in either order), and the period applies.
 */
function PeriodPicker({
  selection,
  range,
  bounds,
  onChange,
}: {
  selection: Selection
  /** The days on screen. */
  range: DateRange
  /** The first and last day with points. */
  bounds: DateRange
  onChange: (selection: Selection) => void
}) {
  const [open, setOpen] = useState(false)
  // What the calendar marks; `first` is the day clicked first, until the
  // second click closes the period.
  const [draft, setDraft] = useState<DateRange>(range)
  const [first, setFirst] = useState<string | null>(null)
  const [month, setMonth] = useState<Date>(() => monthBefore(range.to))
  const startMonth = dayOf(bounds.from)
  const endMonth = dayOf(bounds.to)
  const choose = (next: Selection) => {
    onChange(next)
    setOpen(false)
  }
  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) return
        setDraft(range)
        setFirst(null)
        const opening = monthBefore(range.to)
        setMonth(
          opening < startMonth
            ? new Date(startMonth.getFullYear(), startMonth.getMonth(), 1, 12)
            : opening
        )
      }}
    >
      <PopoverTrigger
        render={<Button variant="outline" className="tabular-nums" />}
        aria-label={`Período: ${rangeName(range)}`}
      >
        <CalendarIcon data-icon="inline-start" aria-hidden="true" />
        {historyDate(range.from)} a {historyDate(range.to)}
      </PopoverTrigger>
      <PopoverContent
        align="end"
        className="flex w-auto flex-col gap-3 p-3 sm:flex-row"
      >
        <Calendar
          mode="range"
          numberOfMonths={2}
          selected={{ from: dayOf(draft.from), to: dayOf(draft.to) }}
          onSelect={(_, clicked) => {
            const day = isoOf(clicked)
            if (first == null) {
              setFirst(day)
              setDraft({ from: day, to: day })
              return
            }
            const next =
              day < first ? { from: day, to: first } : { from: first, to: day }
            setDraft(next)
            choose({ range: next })
          }}
          month={month}
          onMonthChange={setMonth}
          captionLayout="dropdown"
          startMonth={startMonth}
          endMonth={endMonth}
          disabled={[
            { dayOfWeek: [0, 6] },
            { before: startMonth },
            { after: endMonth },
          ]}
          classNames={{
            months: "relative flex flex-col gap-4 sm:flex-row sm:gap-6",
            // Month and year read as text with a chevron, not as boxed fields.
            dropdown_root:
              "relative rounded-md hover:bg-accent focus-within:ring-2 focus-within:ring-ring",
            // The ends of the period stand out; the days between are a band.
            selected: "",
            range_start:
              "rounded-l-md bg-accent [&>button]:bg-primary [&>button]:text-primary-foreground [&>button]:hover:bg-primary",
            range_end:
              "rounded-r-md bg-accent [&>button]:bg-primary [&>button]:text-primary-foreground [&>button]:hover:bg-primary",
            range_middle: "bg-accent [&>button]:rounded-none",
          }}
        />
        <div
          role="group"
          aria-label="Períodos prontos"
          className="flex flex-wrap gap-1 sm:w-40 sm:flex-col sm:flex-nowrap sm:border-l sm:pl-3"
        >
          {PRESETS.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-pressed={
                "preset" in selection && selection.preset === item.value
              }
              onClick={() => choose({ preset: item.value })}
              className="h-8 rounded-md px-2.5 text-left text-sm whitespace-nowrap text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring aria-pressed:bg-muted aria-pressed:font-medium aria-pressed:text-foreground"
            >
              {item.label}
            </button>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  )
}

export function PortfolioEvolutionView({
  data,
  portfolios,
  initialSelection,
  initialView = DEFAULT_VIEW,
  initialBenchmarks = null,
}: {
  /** The whole history: every period is cut from it on screen. */
  data: PortfolioEvolution
  portfolios: PortfolioItem[]
  initialSelection: Selection
  initialView?: View
  /** The default comparison lines from the first day, fetched with the page. */
  initialBenchmarks?: Benchmarks | null
}) {
  const { investmentMoney } = useMoney()
  const hiddenValues = useHiddenValues()
  const router = useRouter()
  const [selection, setSelection] = useState<Selection>(initialSelection)
  const [view, setView] = useState<View>(initialView)
  const portfolioId = data.portfolio_id ?? undefined
  const full = data
  const { setWallet, setScope } = useInvestmentNavigation()
  useEffect(() => {
    setScope({ portfolioId, section: "open" })
  }, [portfolioId, setScope])
  useEffect(() => {
    if (portfolios.length < 2) return
    setWallet({
      options: [
        { value: "all", label: "Todos" },
        ...portfolios.map((item) => ({
          value: String(item.id),
          label: item.name,
        })),
      ],
      selected: portfolioId ? String(portfolioId) : "all",
      onSelect: (value) =>
        router.push(
          evolutionHref(
            value === "all" ? undefined : Number(value),
            selection,
            view
          )
        ),
    })
    return () => setWallet(null)
  }, [portfolios, portfolioId, selection, view, router, setWallet])

  const shownRange =
    "range" in selection
      ? selection.range
      : presetRange(full.points, selection.preset)
  const { base, points } = shownRange
    ? rangePoints(full.points, shownRange)
    : { base: null, points: [] }
  const summary = periodSummary(base, points)
  const periodName =
    "range" in selection
      ? rangeName(selection.range)
      : PRESETS.find((item) => item.value === selection.preset)!.name
  const startQuota = Number(base?.quota ?? "1")
  // Downloaded from the first day; each period rebases them.
  const fullStart = full.points[0]?.day
  const benchmarks = useBenchmarks(
    fullStart,
    DEFAULT_BENCHMARKS,
    initialBenchmarks
  )
  // The CDI is the Sharpe's risk-free, whether its line is shown or not.
  const riskFree = useBenchmarks(fullStart, ["cdi"], initialBenchmarks)
  const fullPoints = full.points
  const fullDays = useMemo(
    () => fullPoints.map((point) => point.day),
    [fullPoints]
  )
  const fullQuotas = useMemo(
    () => fullPoints.map((point) => Number(point.quota)),
    [fullPoints]
  )
  const cdiSeries = riskFree.series("cdi")
  const risk = useMemo(() => {
    if (!fullDays.length) return null
    const cdi = cdiSeries
      ? benchmarkChanges(cdiSeries, fullDays, fullDays[0]).map((change) =>
          change == null ? null : 1 + change
        )
      : []
    return new Map(
      riskSeries(fullDays, fullQuotas, cdi).map((point) => [point.day, point])
    )
  }, [fullDays, fullQuotas, cdiSeries])
  const years = useMemo(
    () => monthlyReturns(fullDays, fullQuotas),
    [fullDays, fullQuotas]
  )
  const flowYears = useMemo(() => monthlyFlows(fullPoints), [fullPoints])
  const { series: benchmarkSeries, shown: shownCodes } = benchmarks
  const comparisons = useMemo<MonthlyComparison[]>(
    () =>
      BENCHMARKS.flatMap((item) => {
        const series = shownCodes.includes(item.code)
          ? benchmarkSeries(item.code)
          : undefined
        if (!series?.points.length || !fullDays.length) return []
        const levels = benchmarkChanges(series, fullDays, fullDays[0]).map(
          (change) => (change == null ? null : 1 + change)
        )
        return [
          {
            code: item.code,
            label: item.label,
            values: compareYears(
              fullDays,
              fullQuotas,
              levels,
              item.code === "cdi"
            ),
          },
        ]
      }),
    [benchmarkSeries, shownCodes, fullDays, fullQuotas]
  )
  const shownPoints = base ? [base, ...points] : points
  const days = shownPoints.map((point) => point.day)
  const baseDay = days[0]
  const changes = Object.fromEntries(
    BENCHMARKS.map(({ code }) => [
      code,
      benchmarks.series(code)
        ? benchmarkChanges(benchmarks.series(code), days, baseDay)
        : null,
    ])
  )
  const shownBenchmarks = BENCHMARKS.filter(({ code }) =>
    changes[code]?.some((value) => value != null)
  )
  const rebased = (code: BenchmarkCode, index: number) => {
    const change = changes[code]?.[index]
    return change == null ? null : 1 + change
  }
  const chart: ChartPoint[] = shownPoints.map((point, index) => ({
    day: timestamp(point.day),
    date: point.day,
    applied: Number(point.applied),
    market_value: Number(point.market_value),
    result: Number(point.result) - Number(base?.result ?? "0"),
    quota: Number(point.quota) / startQuota,
    ...Object.fromEntries(
      shownBenchmarks.map(({ code }) => [code, rebased(code, index)])
    ),
    source: point,
  }))
  // The quota axis reads as the return since the start of the period.
  const axis = returnAxis(
    chart.flatMap((point) => [
      point.quota,
      ...shownBenchmarks.map((item) => point[item.code]),
    ])
  )
  // The period's days of the risk charts, measured over the whole history.
  const riskPoints = risk
    ? chart.flatMap((point) => {
        const item = risk.get(point.date)
        return item
          ? [
              {
                day: point.day,
                date: point.date,
                drawdown: item.drawdown,
                volatility: item.volatility,
                sharpe: item.sharpe,
              },
            ]
          : []
      })
    : []
  // Volatility and Sharpe need a full window of 252 sessions.
  const rolling = hasRollingWindow(fullDays.length)
  // Funds with come-cotas in the period: its column in the data table.
  const withheld = points.some((point) => Number(point.taxes ?? 0) !== 0)

  const unavailable = (value: number | null | undefined, text: string) =>
    value == null ? "Indisponível" : text
  const moneyColumns: ChartDataColumn<ChartPoint>[] = [
    {
      label: "Valor da posição",
      value: (row) => (
        <MoneyText text={investmentMoney(row.source.market_value, BRL)} />
      ),
    },
    {
      label: "Aportado líquido",
      value: (row) => (
        <MoneyText text={investmentMoney(row.source.applied, BRL)} />
      ),
    },
    {
      label: "Resultado no período",
      value: (row) => (
        <MoneyText text={investmentMoney(String(row.result), BRL)} />
      ),
    },
    {
      label: "Compras",
      value: (row) => (
        <MoneyText text={investmentMoney(row.source.purchases, BRL)} />
      ),
    },
    {
      label: "Vendas",
      value: (row) => (
        <MoneyText text={investmentMoney(row.source.sales, BRL)} />
      ),
    },
    {
      label: "Proventos",
      value: (row) => (
        <MoneyText text={investmentMoney(row.source.distributions, BRL)} />
      ),
    },
    ...(withheld
      ? [
          {
            label: "Come-cotas",
            value: (row: ChartPoint) => (
              <MoneyText text={investmentMoney(row.source.taxes ?? "0", BRL)} />
            ),
          },
        ]
      : []),
  ]
  // The risk charts' numbers are here too: one table for the tab's charts.
  const quotaColumns: ChartDataColumn<ChartPoint>[] = [
    { label: "Cota", value: (row) => quotaFormat.format(row.quota) },
    ...shownBenchmarks.map((item) => ({
      label: item.label,
      value: (row: ChartPoint) =>
        unavailable(row[item.code], quotaFormat.format(row[item.code] ?? 0)),
    })),
    {
      label: "Drawdown",
      value: (row) => {
        const value = risk?.get(row.date)?.drawdown
        return unavailable(value, investmentPercent(value ?? 0, 2, true))
      },
    },
    ...(rolling
      ? [
          {
            label: "Volatilidade em 1 ano",
            value: (row: ChartPoint) => {
              const value = risk?.get(row.date)?.volatility
              return unavailable(value, investmentPercent(value ?? 0, 2, false))
            },
          },
          {
            label: "Sharpe em 1 ano",
            value: (row: ChartPoint) => {
              const value = risk?.get(row.date)?.sharpe
              return unavailable(
                value,
                (value ?? 0).toLocaleString("pt-BR", {
                  maximumFractionDigits: 2,
                })
              )
            },
          },
        ]
      : []),
  ]
  const span =
    days.length > 0
      ? `de ${historyDate(days[0])} a ${historyDate(days[days.length - 1])}`
      : ""
  const valueSummary = !summary
    ? ""
    : hiddenValues
      ? "Valores ocultos."
      : `No último dia: valor da posição ${investmentMoney(summary.marketValue, BRL)}, resultado no período ${investmentMoney(summary.result, BRL)}.`
  const quotaSummary = summary
    ? [
        `Carteira: ${investmentPercent(summary.quotaReturn, 2, true)}`,
        ...shownBenchmarks.flatMap((item) => {
          const change = changes[item.code]?.findLast((value) => value != null)
          return change == null
            ? []
            : [`${item.label}: ${investmentPercent(change, 2, true)}`]
        }),
      ].join("; ")
    : ""

  const historyBounds = {
    from: full.points[0]?.day ?? full.through,
    to: full.points.at(-1)?.day ?? full.through,
  }
  const changeSelection = (next: Selection) => {
    setSelection(next)
    window.history.replaceState(
      null,
      "",
      evolutionHref(portfolioId, next, view)
    )
  }
  const changeView = (next: View) => {
    setView(next)
    window.history.replaceState(
      null,
      "",
      evolutionHref(portfolioId, selection, next)
    )
  }

  if (!full.points.length) {
    return (
      <div className="grid min-w-0 gap-8">
        <PageHeader
          title="Quanto a carteira rendeu"
          description="Valor da posição, valor investido e cota da carteira, dia a dia."
        />
        <Empty className="min-h-64 border px-6 py-12">
          <EmptyHeader>
            <EmptyTitle role="heading" aria-level={2} className="text-lg">
              Nenhuma operação ainda
            </EmptyTitle>
            <EmptyDescription>
              A evolução começa na primeira compra registrada.
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <Button
              variant="outline"
              nativeButton={false}
              render={<Link href="/investments" />}
            >
              Voltar para os investimentos
            </Button>
          </EmptyContent>
        </Empty>
        {full.limitations.map((item) => (
          <p key={item} className="text-sm text-muted-foreground">
            {item}
          </p>
        ))}
      </div>
    )
  }

  const metrics = summary
    ? [
        {
          label: "Valor da posição",
          value: <Money value={summary.marketValue} currency={BRL} />,
          detail: `em ${historyDate(summary.day)}`,
        },
        {
          label: "Valor investido",
          value: <Money value={summary.invested} currency={BRL} />,
          detail: "custo do que está em carteira",
        },
        {
          label: "Resultado no período",
          value: <Change amount={summary.result} currency={BRL} />,
          // The quota leaves the tax of a redemption out: the result says it.
          detail:
            Number(summary.redemptionTaxes) > 0 || summary.hasDistributions ? (
              <>
                {Number(summary.redemptionTaxes) > 0 ? (
                  <span className="whitespace-nowrap">
                    <Change
                      amount={String(
                        Number(summary.result) + Number(summary.redemptionTaxes)
                      )}
                      currency={BRL}
                    />{" "}
                    antes do IR
                    {summary.hasDistributions ? " ·" : null}
                  </span>
                ) : null}
                {Number(summary.redemptionTaxes) > 0 && summary.hasDistributions
                  ? " "
                  : null}
                {/* Each part stays whole: a narrow column breaks between them. */}
                {summary.hasDistributions ? (
                  <span className="whitespace-nowrap">inclui proventos</span>
                ) : null}
              </>
            ) : null,
        },
        {
          label: "Rentabilidade da cota",
          value: <Percent ratio={summary.quotaReturn} />,
          detail: periodName,
        },
      ]
    : []

  return (
    <div className="grid min-w-0 gap-8">
      <PageHeader
        title="Quanto a carteira rendeu"
        description={
          summary ? (
            <>
              A carteira {summary.quotaReturn >= 0 ? "rendeu" : "perdeu"}{" "}
              {investmentPercent(Math.abs(summary.quotaReturn), 1, false)}{" "}
              {periodName}, descontados aportes e vendas.
            </>
          ) : (
            `Sem operações ${periodName}.`
          )
        }
        actions={
          shownRange ? (
            <PeriodPicker
              selection={selection}
              range={shownRange}
              bounds={historyBounds}
              onChange={changeSelection}
            />
          ) : null
        }
      />
      {summary ? (
        <>
          <Tabs
            value={view}
            onValueChange={(value) => changeView(value as View)}
            className="gap-8"
          >
            <TabsList aria-label="Visão da evolução">
              {VIEWS.map((item) => (
                <TabsTrigger key={item.value} value={item.value}>
                  {item.label}
                </TabsTrigger>
              ))}
            </TabsList>
            <section
              aria-label="Resumo do período"
              className="grid min-w-0 gap-4"
            >
              <MetricGrid metrics={metrics} />
            </section>
            <TabsContent value="financial" className="grid min-w-0 gap-8">
              <section
                aria-labelledby="value-title"
                className="grid min-w-0 gap-3"
              >
                <h2 id="value-title" className="text-lg font-medium">
                  Patrimônio
                </h2>
                <figure className="grid min-w-0 gap-3">
                  <p id="value-summary" className="sr-only">
                    {valueSummary}
                  </p>
                  <div className="relative min-w-0">
                    <ChartContainer
                      className="aspect-auto h-64 w-full sm:h-80"
                      config={{
                        market_value: {
                          label: "Valor da posição",
                          color: "var(--chart-5)",
                        },
                        applied: {
                          label: "Aportado líquido",
                          color: "var(--chart-3)",
                        },
                      }}
                    >
                      <ComposedChart
                        data={chart}
                        accessibilityLayer
                        aria-label={`Gráfico do patrimônio, em reais, ${span}`}
                        aria-describedby="value-summary"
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
                          tickFormatter={axisDate(chart)}
                          minTickGap={48}
                          tickLine={false}
                          axisLine={false}
                        />
                        <YAxis
                          tickFormatter={
                            hiddenValues ? hiddenTick : compactMoney
                          }
                          tickLine={false}
                          axisLine={false}
                          width={72}
                          tick={{ textAnchor: "start", x: 0 }}
                          tickCount={4}
                        />
                        <Tooltip content={<EvolutionTooltip quota={false} />} />
                        <Line
                          dataKey="applied"
                          type="stepAfter"
                          stroke="var(--chart-3)"
                          strokeDasharray="5 4"
                          strokeWidth={2}
                          dot={chart.length === 1}
                          isAnimationActive={false}
                        />
                        <Area
                          dataKey="market_value"
                          type="linear"
                          fill="var(--chart-5)"
                          fillOpacity={0.04}
                          stroke="var(--chart-5)"
                          strokeWidth={2}
                          dot={chart.length === 1}
                          isAnimationActive={false}
                        />
                      </ComposedChart>
                    </ChartContainer>
                    <ul
                      aria-label="Linhas do gráfico"
                      className="pointer-events-none absolute top-2 left-20 flex flex-wrap gap-x-4 gap-y-1 text-sm"
                    >
                      <li className="flex items-center gap-1.5">
                        <BenchmarkKey color="var(--chart-5)" />
                        Valor da posição
                      </li>
                      <li className="flex items-center gap-1.5">
                        <BenchmarkKey color="var(--chart-3)" dash="5 4" />
                        Aportado líquido
                      </li>
                    </ul>
                  </div>
                  <figcaption className="text-sm">
                    <p className="text-muted-foreground">
                      Aportado líquido é o dinheiro novo nos investimentos:
                      compras menos vendas e proventos. O lucro de uma venda
                      reaplicado não conta como dinheiro novo.
                    </p>
                  </figcaption>
                </figure>
                <ChartData
                  of="do patrimônio"
                  caption={`Patrimônio por dia, em reais, ${periodName}, do mais recente ao mais antigo.`}
                  rows={() => [...chart]}
                  columns={moneyColumns}
                />
              </section>
              {flowYears.length ? (
                <MonthlyFlowsTable years={flowYears} />
              ) : null}
            </TabsContent>
            <TabsContent value="portfolio" className="grid min-w-0 gap-8">
              <section
                aria-labelledby="quota-title"
                className="grid min-w-0 gap-3"
              >
                <div className="flex min-h-8 flex-wrap items-center justify-between gap-3">
                  <h2 id="quota-title" className="text-lg font-medium">
                    Cota
                  </h2>
                  <BenchmarkToggles benchmarks={benchmarks} />
                </div>
                <figure className="grid min-w-0 gap-3">
                  <p id="quota-summary" className="sr-only">
                    {quotaSummary}
                  </p>
                  <ChartContainer
                    className="aspect-auto h-64 w-full sm:h-80"
                    config={{
                      quota: { label: "Cota", color: "var(--chart-5)" },
                      ...benchmarkChartConfig(),
                    }}
                  >
                    <ComposedChart
                      data={chart}
                      accessibilityLayer
                      aria-label={`Gráfico da rentabilidade da cota, em %, ${span}`}
                      aria-describedby="quota-summary"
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
                        tickFormatter={axisDate(chart)}
                        minTickGap={48}
                        tickLine={false}
                        axisLine={false}
                      />
                      <YAxis
                        tickFormatter={(value: number) =>
                          investmentPercent(value - 1, axis.digits, true)
                        }
                        domain={axis.domain}
                        ticks={axis.ticks}
                        tickLine={false}
                        axisLine={false}
                        width={56}
                        tick={{ textAnchor: "start", x: 0 }}
                      />
                      <Tooltip content={<EvolutionTooltip quota />} />
                      {shownBenchmarks.map((item) => (
                        <Line
                          key={item.code}
                          dataKey={item.code}
                          type="linear"
                          stroke={item.color}
                          strokeDasharray={item.dash}
                          strokeWidth={1.5}
                          dot={false}
                          connectNulls={false}
                          isAnimationActive={false}
                        />
                      ))}
                      <Line
                        dataKey="quota"
                        type="linear"
                        stroke="var(--chart-5)"
                        strokeWidth={2}
                        dot={chart.length === 1}
                        isAnimationActive={false}
                      />
                    </ComposedChart>
                  </ChartContainer>
                  <BenchmarkStatus
                    benchmarks={benchmarks}
                    until={full.points.at(-1)?.day}
                  />
                  {/*
                    Sem nota sobre o método na tela, até alguém perguntar. Se
                    perguntarem, o texto era:
                    "Começa em 1,00 no início do período e só se move com preços e
                    proventos; aportes e vendas não a alteram. Por não mudar com
                    compras e vendas, a cota compara períodos com valores
                    investidos diferentes. O provento conta no dia em que o preço
                    cai por ele, não no pagamento. A cota é antes do imposto de
                    renda: o come-cotas não conta como perda, e a cota de cada
                    fundo acompanha a publicada na CVM."
                  */}
                  <figcaption className="text-sm">
                    <BenchmarkLegend label="Carteira" lines={shownBenchmarks} />
                  </figcaption>
                </figure>
                <ChartData
                  of={riskPoints.length ? "da cota e do risco" : "da cota"}
                  caption={`Cota da carteira por dia, ${periodName}, do mais recente ao mais antigo. Cota${shownBenchmarks.length ? ` e ${listLabels(shownBenchmarks.map((item) => item.label))}` : ""} em base 1 no início do período.`}
                  rows={() => [...chart]}
                  columns={quotaColumns}
                />
              </section>
              {riskPoints.length ? (
                <div className="grid min-w-0 gap-8 md:grid-cols-2 md:gap-6 lg:grid-cols-3">
                  <RiskChart
                    points={riskPoints}
                    metric="drawdown"
                    tickFormatter={axisDate(chart)}
                  />
                  {rolling ? (
                    <>
                      <RiskChart
                        points={riskPoints}
                        metric="volatility"
                        tickFormatter={axisDate(chart)}
                      />
                      <RiskChart
                        points={riskPoints}
                        metric="sharpe"
                        tickFormatter={axisDate(chart)}
                      />
                    </>
                  ) : null}
                </div>
              ) : null}
              {years.length ? (
                <MonthlyReturnsTable years={years} comparisons={comparisons} />
              ) : null}
            </TabsContent>
          </Tabs>
        </>
      ) : null}
      {full.limitations.map((item) => (
        <p key={item} className="text-sm text-muted-foreground">
          {item}
        </p>
      ))}
    </div>
  )
}
