import type { Metadata } from "next"
import { PortfolioEvolutionView } from "@/components/reports/portfolio-evolution-view"
import { getBenchmarks, getPortfolio, getPortfolioEvolution } from "@/lib/api"
import { positiveId } from "@/lib/investments/context"
import { DEFAULT_BENCHMARKS } from "@/lib/reports/benchmarks"
import {
  evolutionSelection,
  evolutionView,
} from "@/lib/reports/portfolio-evolution"

export const metadata: Metadata = { title: "Evolução" }

export default async function EvolutionPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const query = await searchParams
  const text = (key: string) =>
    typeof query[key] === "string" ? (query[key] as string) : undefined
  const portfolioId = positiveId(text("portfolio_id"))
  const selection = evolutionSelection(text("period"), text("from"), text("to"))
  const view = evolutionView(text("view"))
  // The whole history: every period, the risk charts and the monthly table
  // are cut from it on screen.
  const [data, overview] = await Promise.all([
    getPortfolioEvolution(portfolioId),
    getPortfolio(),
  ])
  // The chart opens with its comparison line (the CDI, also the Sharpe's
  // risk-free) already drawn, from the history's first day.
  const start = data.points[0]?.day
  const benchmarks = start
    ? await getBenchmarks(start, DEFAULT_BENCHMARKS)
    : null
  return (
    <div className="mx-auto w-full max-w-6xl">
      <PortfolioEvolutionView
        key={data.portfolio_id ?? "all"}
        data={data}
        portfolios={overview.portfolios}
        initialSelection={selection}
        initialView={view}
        initialBenchmarks={benchmarks}
      />
    </div>
  )
}
