import type { Metadata } from "next"
import { LiquidityView } from "@/components/reports/liquidity-view"
import { getLiquidity, getPortfolio } from "@/lib/api"
import { positiveId } from "@/lib/investments/context"

export const metadata: Metadata = { title: "Liquidez" }

export default async function LiquidityPage({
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
    getLiquidity(portfolioId),
    getPortfolio(),
  ])
  return (
    <div className="mx-auto w-full max-w-6xl">
      <LiquidityView data={data} portfolios={overview.portfolios} />
    </div>
  )
}
