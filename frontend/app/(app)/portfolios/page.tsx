import type { Metadata } from "next"
import { PortfolioManager } from "@/components/account/portfolio-manager"
import { getPortfolio } from "@/lib/api"

export const metadata: Metadata = { title: "Portfólios" }

export default async function PortfoliosPage() {
  const overview = await getPortfolio()
  return (
    <div className="mx-auto w-full max-w-6xl">
      <PortfolioManager initial={overview.portfolios} />
    </div>
  )
}
