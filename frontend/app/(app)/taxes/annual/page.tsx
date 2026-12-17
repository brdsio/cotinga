import type { Metadata } from "next"
import { AnnualReturnView } from "@/components/reports/income-tax-view"
import { getIncomeTax, getPortfolio } from "@/lib/api"
import { positiveId } from "@/lib/investments/context"

export const metadata: Metadata = { title: "Declaração anual" }

export default async function AnnualReturnPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const query = await searchParams
  const year = typeof query.year === "string" ? Number(query.year) : NaN
  const current = new Date().getFullYear()
  // Each portfolio is one taxpayer; without one, the backend takes the first.
  const portfolioId = positiveId(
    typeof query.portfolio_id === "string" ? query.portfolio_id : undefined
  )
  const [first, overview] = await Promise.all([
    getIncomeTax(
      Number.isInteger(year) && year >= 1990 && year <= current
        ? year
        : undefined,
      portfolioId
    ),
    getPortfolio(),
  ])
  // Without a year, open the one being declared: last year's calendar.
  const data =
    !Number.isInteger(year) && first.years.includes(current - 1)
      ? await getIncomeTax(current - 1, first.portfolio_id)
      : first
  return (
    <div className="mx-auto w-full max-w-6xl">
      <AnnualReturnView
        key={`${data.portfolio_id}:${data.year}`}
        data={data}
        portfolios={overview.portfolios}
      />
    </div>
  )
}
