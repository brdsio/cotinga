import type { Metadata } from "next"
import { AllocationView } from "@/components/reports/allocation-view"
import { getAllocation, getPortfolio } from "@/lib/api"
import { positiveId } from "@/lib/investments/context"

export const metadata: Metadata = { title: "Alocação" }

export default async function AllocationPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const query = await searchParams
  // Without a portfolio, every one ("Todos"), as in Investimentos.
  const portfolioId = positiveId(
    typeof query.portfolio_id === "string" ? query.portfolio_id : undefined
  )
  const [data, overview] = await Promise.all([
    getAllocation(portfolioId),
    getPortfolio(),
  ])
  return (
    <div className="mx-auto w-full max-w-6xl">
      <AllocationView data={data} portfolios={overview.portfolios} />
    </div>
  )
}
