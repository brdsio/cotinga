import type { Metadata } from "next"
import { BrokerageNoteImport } from "@/components/listed/brokerage-note-import"
import { getPortfolio } from "@/lib/api"
import { positiveId } from "@/lib/investments/context"

export const metadata: Metadata = { title: "Importar notas de corretagem" }

export default async function ImportBrokerageNotePage({
  searchParams,
}: {
  searchParams: Promise<{ portfolio?: string }>
}) {
  const [overview, params] = await Promise.all([getPortfolio(), searchParams])
  const portfolioId = positiveId(params.portfolio)
  return (
    <div className="mx-auto w-full max-w-6xl">
      <BrokerageNoteImport
        overview={overview}
        initialPortfolioId={
          overview.portfolios.some((item) => item.id === portfolioId)
            ? portfolioId
            : undefined
        }
      />
    </div>
  )
}
