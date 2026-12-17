import type { Metadata } from "next"
import { GuaranteesView } from "@/components/reports/guarantees-view"
import { getGuarantees, getPortfolio } from "@/lib/api"
import { positiveId } from "@/lib/investments/context"

export const metadata: Metadata = { title: "Garantias" }

export default async function GuaranteesPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const query = await searchParams
  // Each portfolio is one CPF; without one, the backend takes the first.
  const portfolioId = positiveId(
    typeof query.portfolio_id === "string" ? query.portfolio_id : undefined
  )
  const [data, overview] = await Promise.all([
    getGuarantees(portfolioId),
    getPortfolio(),
  ])
  return (
    <div className="mx-auto w-full max-w-6xl">
      <GuaranteesView data={data} portfolios={overview.portfolios} />
    </div>
  )
}
