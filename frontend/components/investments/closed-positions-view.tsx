"use client"

import { investmentPath } from "@/lib/asset-routes"
import { useCallback, useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import Link from "next/link"
import { Button } from "@/components/ui/button"
import {
  PortfolioActivityLine,
  useQuoteRefresh,
} from "@/components/investments/portfolio-activity"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty"
import {
  ClosedPositionsTable,
  closedTaxes,
} from "@/components/investments/closed-positions-table"
import { MetricGrid } from "@/components/shared/metric-grid"
import { PageHeader } from "@/components/shared/page-header"
import { useInvestmentNavigation } from "@/components/shell/investment-navigation"
import type {
  ClosedPosition,
  MarketDataActivity,
  PortfolioOverview,
} from "@/lib/api"
import {
  Change,
  Money,
  ResultChange,
  resultDetail,
} from "@/components/shared/figure"
import { sumDecimals } from "@/lib/investments/position-summary"
import {
  closedPositionsHref,
  closedQuery,
  portfolioTrail,
  type ClosedSort,
} from "@/lib/investments/context"

export function ClosedPositionsView({
  portfolio,
  positions,
  groupReturn = null,
  portfolioId,
  initialSort,
  initialActivity = null,
}: {
  portfolio: PortfolioOverview
  positions: ClosedPosition[]
  /** Time-weighted, after the tax withheld, of the positions listed. */
  groupReturn?: string | null
  portfolioId?: number
  initialSort: ClosedSort
  /** The update queue as the page came: the status line's first state. */
  initialActivity?: MarketDataActivity | null
}) {
  // The closed ones are updated after the wallet, in the daily round: the
  // line follows that group of the queue, without asking for quotes.
  const closedIds = positions.map((item) => item.instrument_id)
  const nothing = useCallback(() => {}, [])
  useQuoteRefresh({
    instrumentIds: [],
    heldIds: closedIds,
    group: "closed",
    onProgress: nothing,
    onSettled: nothing,
  })
  const scope = portfolioId ? `?portfolio_id=${portfolioId}` : ""
  const walletHref = `/investments${scope}`
  const router = useRouter()
  // In the URL, as in the wallet: coming back through the breadcrumb keeps it.
  const [sort, setSort] = useState(initialSort)
  const { setInvestment, setParent, setScope, setWallet } =
    useInvestmentNavigation()
  // Same portfolio switcher as the wallet, in the breadcrumb.
  useEffect(() => {
    if (portfolio.portfolios.length < 2) return
    setWallet({
      options: [
        { value: "all", label: "Todos" },
        ...portfolio.portfolios.map((item) => ({
          value: String(item.id),
          label: item.name,
        })),
      ],
      selected: portfolioId ? String(portfolioId) : "all",
      onSelect: (value) =>
        router.replace(
          closedPositionsHref(value === "all" ? undefined : Number(value), sort)
        ),
    })
    return () => setWallet(null)
  }, [portfolio.portfolios, portfolioId, router, setWallet, sort])
  const portfolios = portfolio.portfolios
  useEffect(() => {
    const trail = portfolioTrail(portfolios, portfolioId, walletHref)
    setInvestment({
      path: "/investments/closed",
      ticker: "Encerrados",
      walletHref: "/investments",
      trail,
    })
    // An investment opened from here starts as "… > Encerrados".
    setParent([
      ...trail,
      { name: "Encerrados", href: closedPositionsHref(portfolioId, sort) },
    ])
    setScope({ portfolioId, section: "closed" })
    return () => setInvestment(null)
  }, [
    portfolios,
    portfolioId,
    scope,
    walletHref,
    setInvestment,
    setParent,
    setScope,
    sort,
  ])
  const count = `${positions.length} ${positions.length === 1 ? "investimento" : "investimentos"}`
  const brl = positions.every((item) => item.currency === "BRL")
  const total = (pick: (item: ClosedPosition) => string) =>
    brl ? sumDecimals(positions.map(pick)) : null
  const money = (value: string | null) =>
    value == null ? "Indisponível" : <Money value={value} currency="BRL" />
  const result = total((item) => item.result)
  const distributions = total((item) => item.distributions)
  const listed = positions.some((item) => item.taxes == null)
  const taxes = brl ? closedTaxes(positions) : null
  // What the price made: the result without distributions, before the taxes
  // withheld, as in the result's tip.
  const appreciation =
    result == null || distributions == null
      ? null
      : sumDecimals([
          result,
          distributions.startsWith("-")
            ? distributions.slice(1)
            : `-${distributions}`,
          ...(taxes != null ? [taxes] : []),
        ])
  const metrics = [
    {
      label: "Resultado",
      value: (
        <ResultChange
          amount={result}
          distributions={listed ? distributions : null}
          taxes={taxes}
          currency="BRL"
        />
      ),
      detail: resultDetail(result != null ? groupReturn : null, distributions),
    },
    {
      label: "Valorização",
      value: <Change amount={appreciation} currency="BRL" />,
    },
    { label: "Proventos", value: money(distributions) },
    { label: "Imposto", value: money(brl ? (taxes ?? "0") : null) },
  ]
  return (
    <div className="grid min-w-0 gap-8">
      <PageHeader
        title="Encerrados"
        description={count}
        actions={
          positions.length ? (
            <PortfolioActivityLine
              initial={initialActivity}
              heldIds={closedIds}
              group="closed"
            />
          ) : null
        }
      />
      {positions.length ? (
        <>
          <section
            aria-label="Resumo dos encerrados"
            className="grid min-w-0 gap-4"
          >
            <MetricGrid metrics={metrics} />
            {!brl ? (
              <p className="text-sm text-muted-foreground">
                Resumo em BRL indisponível: há posições em outras moedas e não
                há conversão cambial disponível.
              </p>
            ) : null}
          </section>
          <ClosedPositionsTable
            positions={positions}
            detailsHref={(item) =>
              `${investmentPath(item)}?${closedQuery(portfolioId, sort)}`
            }
            sort={sort}
            onSort={(next) => {
              setSort(next)
              window.history.replaceState(
                null,
                "",
                closedPositionsHref(portfolioId, next)
              )
            }}
          />
        </>
      ) : (
        <Empty className="min-h-64 border px-6 py-12">
          <EmptyHeader>
            <EmptyTitle role="heading" aria-level={2} className="text-lg">
              Nenhum investimento encerrado
            </EmptyTitle>
            <EmptyDescription>
              Quando você vender tudo o que tem de um ativo, o resultado aparece
              aqui.
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <Button
              variant="outline"
              nativeButton={false}
              render={<Link href={walletHref} />}
            >
              Voltar para os investimentos
            </Button>
          </EmptyContent>
        </Empty>
      )}
    </div>
  )
}
