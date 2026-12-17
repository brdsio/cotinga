import type { Metadata } from "next"
import { ClosedPositionsView } from "@/components/investments/closed-positions-view"
import {
  getClosedPositions,
  getGroupReturns,
  getMarketDataActivity,
  getPortfolio,
} from "@/lib/api"
import { closedSort, positiveId } from "@/lib/investments/context"

export const metadata: Metadata = { title: "Encerrados" }

export default async function ClosedPositionsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const query = await searchParams
  const portfolioId = positiveId(
    typeof query.portfolio_id === "string" ? query.portfolio_id : undefined
  )
  const [portfolio, positions, activity] = await Promise.all([
    getPortfolio(),
    getClosedPositions(portfolioId),
    getMarketDataActivity(),
  ])
  // After the tax withheld, as each closed position's percentage.
  const returns = await getGroupReturns(
    positions.map((item) => item.instrument_id),
    portfolioId
  )
  return (
    <div className="mx-auto w-full max-w-6xl">
      <ClosedPositionsView
        portfolio={portfolio}
        positions={positions}
        groupReturn={returns?.net_result_percentage ?? null}
        portfolioId={portfolioId}
        initialActivity={activity}
        initialSort={closedSort(
          typeof query.sort === "string" ? query.sort : undefined,
          typeof query.direction === "string" ? query.direction : undefined
        )}
      />
    </div>
  )
}
