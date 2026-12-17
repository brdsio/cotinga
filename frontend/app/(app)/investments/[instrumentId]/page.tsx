import { cache } from "react"
import type { Metadata } from "next"
import { notFound } from "next/navigation"
import {
  getBankSecurityDetails,
  getGovernmentBondDetails,
  getCorporateDebtDetails,
  getFundDetails,
  getListedDetails,
  getInvestmentClass,
  getPortfolio,
} from "@/lib/api"
import { closedSort, positiveId, walletSort } from "@/lib/investments/context"
import { BankSecurityDetailsView } from "@/components/bank-securities/details-view"
import { GovernmentBondDetailsView } from "@/components/government-bonds/details-view"
import { CorporateDebtDetailsView } from "@/components/corporate-debt/details-view"
import { FundDetailsView } from "@/components/funds/details-view"
import { ListedDetailsView } from "@/components/listed/details-view"

type Props = {
  params: Promise<{ instrumentId: string }>
  searchParams: Promise<Record<string, string | string[] | undefined>>
}

/** The investment and the portfolio or platform it is seen in; null when
 *  the address makes no sense. */
async function readAddress({ params, searchParams }: Props) {
  const [{ instrumentId }, query] = await Promise.all([params, searchParams])
  const id = positiveId(instrumentId)
  if (!id) return null
  const scope = new URLSearchParams()
  for (const field of ["portfolio_id", "investment_account_id"]) {
    const raw = query[field]
    if (raw !== undefined) {
      const value = positiveId(typeof raw === "string" ? raw : undefined)
      if (!value) return null
      scope.set(field, String(value))
    }
  }
  return { id, at: scope.toString(), query }
}

/** Once per request: the title and the page read the same answer. */
const loadInvestment = cache(async (id: number, at: string) => {
  const investment = await getInvestmentClass(id)
  switch (investment?.segment) {
    case undefined:
      return null
    case "funds": {
      const data = await getFundDetails(id, at)
      return data && { segment: "funds" as const, name: data.name, data }
    }
    case "government-bonds": {
      const data = await getGovernmentBondDetails(id, at)
      return (
        data && { segment: "government-bonds" as const, name: data.name, data }
      )
    }
    case "bank-securities": {
      const data = await getBankSecurityDetails(id, at)
      return (
        data && { segment: "bank-securities" as const, name: data.name, data }
      )
    }
    case "corporate-debt": {
      const data = await getCorporateDebtDetails(id, at)
      return (
        data && { segment: "corporate-debt" as const, name: data.name, data }
      )
    }
    default: {
      const data = await getListedDetails(id, at)
      return data && { segment: "listed" as const, name: data.ticker, data }
    }
  }
})

export async function generateMetadata(props: Props): Promise<Metadata> {
  const address = await readAddress(props)
  // A failure is the page's to show.
  const investment = address
    ? await loadInvestment(address.id, address.at).catch(() => null)
    : null
  return { title: investment?.name ?? "Investimento" }
}

/** Every investment's page, whatever its class: the API says
 *  which class it is, and the page loads and shows that class's details. */
export default async function InvestmentPage(props: Props) {
  const address = await readAddress(props)
  if (!address) notFound()
  const { id, at, query } = address
  const [investment, overview] = await Promise.all([
    loadInvestment(id, at),
    getPortfolio(),
  ])
  if (!investment) notFound()
  const sortField = typeof query.sort === "string" ? query.sort : undefined
  const direction =
    typeof query.direction === "string" ? query.direction : undefined
  const key = `${id}:${at}`
  const common = {
    overview,
    sort: walletSort(sortField, direction),
    closedSort: closedSort(sortField, direction),
  }
  let view: React.ReactNode
  switch (investment.segment) {
    case "funds":
      view = <FundDetailsView key={key} {...common} initial={investment.data} />
      break
    case "government-bonds":
      view = (
        <GovernmentBondDetailsView
          key={key}
          {...common}
          initial={investment.data}
        />
      )
      break
    case "bank-securities":
      view = (
        <BankSecurityDetailsView
          key={key}
          {...common}
          initial={investment.data}
        />
      )
      break
    case "corporate-debt":
      view = (
        <CorporateDebtDetailsView
          key={key}
          {...common}
          initial={investment.data}
        />
      )
      break
    default:
      view = (
        <ListedDetailsView key={key} {...common} initial={investment.data} />
      )
  }
  return <div className="mx-auto w-full max-w-6xl min-w-0">{view}</div>
}
