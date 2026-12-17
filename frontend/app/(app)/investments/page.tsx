import type { Metadata } from "next"
import { PortfolioView } from "@/components/investments/portfolio-view"
import {
  getClosedPositions,
  getGroupReturns,
  getMarketDataActivity,
  getPortfolio,
  getPositions,
} from "@/lib/api"
import { positiveId, walletSort, walletQuery } from "@/lib/investments/context"
import { parseRegisterLink } from "@/lib/investments/register-link"

export const metadata: Metadata = { title: "Investimentos" }

export default async function InvestmentsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const query = await searchParams
  const portfolioId = positiveId(
    typeof query.portfolio_id === "string" ? query.portfolio_id : undefined
  )
  const sort = walletSort(
    typeof query.sort === "string" ? query.sort : undefined,
    typeof query.direction === "string" ? query.direction : undefined
  )
  // Set by the note import to announce positions it closed.
  const closedNotice =
    typeof query.closed === "string" ? (positiveId(query.closed) ?? 0) : 0
  // `?register=...`: a movement form opens filled (see /llms.txt).
  const registerLink = parseRegisterLink(query)
  const [portfolio, positions, closed, activity] = await Promise.all([
    getPortfolio(),
    getPositions(portfolioId),
    getClosedPositions(portfolioId),
    getMarketDataActivity(),
  ])
  const returns = await getGroupReturns(
    positions.map((item) => item.instrument_id),
    portfolioId
  )
  return (
    <div className="mx-auto w-full max-w-6xl">
      <PortfolioView
        key={`${walletQuery(portfolioId, sort)}:${closedNotice}:${JSON.stringify(registerLink)}`}
        portfolio={portfolio}
        initialPositions={positions}
        initialClosed={closed}
        initialReturn={returns?.result_percentage ?? null}
        initialClosedNotice={closedNotice}
        initialPortfolioId={portfolioId}
        initialSort={sort}
        initialActivity={activity}
        registerLink={registerLink}
      />
    </div>
  )
}
