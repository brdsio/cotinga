import type { Metadata } from "next"
import { InvestmentPlatformManager } from "@/components/account/investment-platform-manager"
import { getPortfolio } from "@/lib/api"

export const metadata: Metadata = { title: "Plataformas de investimento" }

export default async function InvestmentPlatformsPage() {
  const overview = await getPortfolio()
  return (
    <div className="mx-auto w-full max-w-6xl">
      <InvestmentPlatformManager
        initialAccounts={overview.accounts}
        institutions={overview.institutions}
      />
    </div>
  )
}
