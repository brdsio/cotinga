"use client"

import { Children, type ReactNode, useEffect, useMemo, useState } from "react"
import { ChevronDown } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  BENCHMARKS,
  DEFAULT_BENCHMARKS,
  benchmarkGroups,
  daysBetween,
  listLabels,
  type BenchmarkCode,
  type Benchmarks,
} from "@/lib/reports/benchmarks"
import { historyDate } from "@/lib/investments/history"
import { api } from "@/lib/client"

type Status = "idle" | "loading" | "ready" | "error"

// A failed request, or a benchmark still without history (the server's
// first download runs in the background), is asked again after this.
const RETRY_MS = 60_000

/**
 * The benchmarks shown on this chart and their series from `start` on: only
 * the ones shown are asked, again when the choice changes and while a shown
 * one is missing. Every chart opens on its own `initial` ones (CDI, plus
 * the asset's market: `defaultBenchmarks`); a choice stays on that chart.
 */
export function useBenchmarks(
  start: string | null | undefined,
  initial: BenchmarkCode[] = DEFAULT_BENCHMARKS,
  /** The series fetched with the page: the chart opens with them drawn. */
  preloaded: Benchmarks | null = null
) {
  const [shown, setShown] = useState(initial)
  const codes = shown.join(",")
  const key = `${start}?${codes}`
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<{
    key: string
    start: string
    attempt: number
    data: Benchmarks | null
  } | null>(() =>
    // Taken as this choice's answer only when it is from the same start and
    // brings every series shown; otherwise asked as before.
    start &&
    preloaded?.start === start &&
    initial.every((code) => preloaded.series.some((item) => item.code === code))
      ? { key, start, attempt: 0, data: preloaded }
      : null
  )
  const wanted = shown.length > 0 && Boolean(start)
  // The answer for this choice; the last one for this start stays on screen
  // while a new choice is asked.
  const latest = result != null && result.key === key ? result : null
  const fetched = latest != null && latest.attempt === attempt
  const data = result != null && result.start === start ? result.data : null
  const incomplete =
    latest != null &&
    (latest.data == null ||
      shown.some(
        (code) =>
          !latest.data!.series.find((item) => item.code === code)?.points.length
      ))
  useEffect(() => {
    if (!wanted || fetched || !start) return
    const controller = new AbortController()
    api<Benchmarks>("/api/benchmarks", {
      query: { start, codes },
      signal: controller.signal,
    })
      .then((answer) => setResult({ key, start, attempt, data: answer }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        console.error(error)
        setResult({ key, start, attempt, data: null })
      })
    return () => controller.abort()
  }, [wanted, fetched, start, codes, key, attempt])
  useEffect(() => {
    if (!wanted || !fetched || !incomplete) return
    const timer = setTimeout(() => setAttempt((value) => value + 1), RETRY_MS)
    return () => clearTimeout(timer)
  }, [wanted, fetched, incomplete])
  const status: Status = !wanted
    ? "idle"
    : !latest
      ? "loading"
      : latest.data
        ? "ready"
        : "error"
  const toggle = (code: BenchmarkCode) =>
    setShown(
      shown.includes(code)
        ? shown.filter((item) => item !== code)
        : BENCHMARKS.map((item) => item.code).filter(
            (item) => item === code || shown.includes(item)
          )
    )
  const series = useMemo(
    () => (code: BenchmarkCode) =>
      shown.includes(code)
        ? data?.series.find((item) => item.code === code)
        : undefined,
    [shown, data]
  )
  return { shown, toggle, series, status, data }
}

export function BenchmarkKey({
  color,
  dash,
}: {
  color: string
  dash?: string
}) {
  return (
    // Inline size: the menu items force their icons to 16px.
    <svg
      viewBox="0 0 24 16"
      className="shrink-0"
      style={{ width: 24, height: 16 }}
      aria-hidden="true"
    >
      <line
        x1="0"
        y1="8"
        x2="24"
        y2="8"
        stroke={color}
        strokeWidth={2}
        strokeDasharray={dash}
      />
    </svg>
  )
}

// The latest CDI rate and close arrive the next morning; a long weekend
// with a holiday stays under a week.
const STALE_DAYS = 7

/**
 * "Indicadores", on the chart's tabs row: every benchmark by group to show or
 * hide. The lines shown are keyed in the legend below the chart.
 */
export function BenchmarkToggles({
  benchmarks,
}: {
  benchmarks: ReturnType<typeof useBenchmarks>
}) {
  const { shown, toggle } = benchmarks
  const groups = benchmarkGroups()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button variant="outline" />}>
        Indicadores
        <ChevronDown data-icon="inline-end" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-max min-w-48">
        {groups.map((group, index) => (
          <DropdownMenuGroup key={group.name}>
            {index ? <DropdownMenuSeparator /> : null}
            <DropdownMenuLabel>{group.name}</DropdownMenuLabel>
            {group.items.map((item) => (
              <DropdownMenuCheckboxItem
                key={item.code}
                checked={shown.includes(item.code)}
                onCheckedChange={() => toggle(item.code)}
                className="whitespace-nowrap"
              >
                <BenchmarkKey color={item.color} dash={item.dash} />
                {item.label}
              </DropdownMenuCheckboxItem>
            ))}
          </DropdownMenuGroup>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/**
 * Below the chart: the main line ("Fundo", the ticker, "Carteira") and the
 * benchmarks drawn, then, past a divider, the event markers (`children`).
 */
export function BenchmarkLegend({
  label,
  lines,
  children,
}: {
  label: string
  lines: readonly {
    code: string
    label: string
    color: string
    dash?: string
  }[]
  children?: ReactNode
}) {
  const list = "flex flex-wrap gap-x-4 gap-y-1"
  const markers = Children.toArray(children)
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
      <ul aria-label="Linhas do gráfico" className={list}>
        <li className="flex items-center gap-1.5">
          <BenchmarkKey color="var(--chart-5)" />
          {label}
        </li>
        {lines.map((line) => (
          <li key={line.code} className="flex items-center gap-1.5">
            <BenchmarkKey color={line.color} dash={line.dash} />
            {line.label}
          </li>
        ))}
      </ul>
      {markers.length ? (
        <>
          <span className="h-4 w-px bg-border" aria-hidden="true" />
          <ul aria-label="Eventos" className={list}>
            {markers}
          </ul>
        </>
      ) : null}
    </div>
  )
}

/** Below the chart: loading, failure, or a benchmark without recent history. */
export function BenchmarkStatus({
  benchmarks,
  until,
}: {
  benchmarks: ReturnType<typeof useBenchmarks>
  /** The chart's last day: a benchmark stored only well before it is stale. */
  until?: string
}) {
  const { shown, status, data } = benchmarks
  const missing = BENCHMARKS.filter(
    (item) =>
      shown.includes(item.code) &&
      status === "ready" &&
      !data?.series.find((series) => series.code === item.code)?.points.length
  )
  const stale = BENCHMARKS.flatMap((item) => {
    const through = data?.series.find(
      (series) => series.code === item.code
    )?.through
    return shown.includes(item.code) &&
      status === "ready" &&
      until &&
      through &&
      daysBetween(through, until) > (item.staleDays ?? STALE_DAYS)
      ? [`${item.label} atualizado só até ${historyDate(through)}`]
      : []
  })
  // No line while the indices load: the legend already names them and their
  // lines just appear, instead of a notice that pushes the legend and comes
  // and goes on every visit.
  return (
    <p role="status" className="text-sm text-muted-foreground empty:hidden">
      {status === "error"
        ? "Não foi possível carregar os índices. Nova tentativa em 1 minuto."
        : missing.length
          ? `${listLabels(missing.map((item) => item.label))} ainda sem histórico no período: o download acontece em segundo plano, junto com os dados de mercado.`
          : stale.length
            ? `${stale.join("; ")}: a linha para aí até a próxima atualização.`
            : null}
    </p>
  )
}
