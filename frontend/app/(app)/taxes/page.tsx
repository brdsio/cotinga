import type { Metadata } from "next"
import { IncomeTaxView } from "@/components/reports/income-tax-view"
import { getIncomeTax, getPortfolio } from "@/lib/api"
import { positiveId } from "@/lib/investments/context"

export const metadata: Metadata = { title: "DARF" }

export default async function IncomeTaxPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const query = await searchParams
  const year = typeof query.year === "string" ? Number(query.year) : NaN
  // Each portfolio is one taxpayer; without one, the backend takes the first.
  const portfolioId = positiveId(
    typeof query.portfolio_id === "string" ? query.portfolio_id : undefined
  )
  const [data, overview] = await Promise.all([
    getIncomeTax(
      Number.isInteger(year) && year >= 1990 && year <= new Date().getFullYear()
        ? year
        : undefined,
      portfolioId
    ),
    getPortfolio(),
  ])
  const month =
    typeof query.month === "string" && /^(0[1-9]|1[0-2])$/.test(query.month)
      ? `${data.year}-${query.month}-01`
      : undefined
  return (
    <div className="mx-auto w-full max-w-6xl">
      <IncomeTaxView
        key={`${data.portfolio_id}:${data.year}`}
        data={data}
        portfolios={overview.portfolios}
        initialMonth={month}
      />
    </div>
  )
}
