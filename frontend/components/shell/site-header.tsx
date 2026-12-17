"use client"

import { Fragment } from "react"
import Link from "next/link"
import { usePathname } from "next/navigation"
import {
  useInvestmentNavigation,
  type WalletSwitcher,
} from "@/components/shell/investment-navigation"

import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { SidebarTrigger, useSidebar } from "@/components/ui/sidebar"
import { HiddenValuesToggle } from "@/components/shell/hidden-values"
import { isDetailPath, isUnderDetailSegment } from "@/lib/asset-routes"

// The income tax pages, under "Imposto de renda" as in the menu.
const taxSections: Record<string, string> = {
  "/taxes": "DARF",
  "/taxes/annual": "Declaração",
}

// Pages that are an action of a list, not a section of the menu: the
// breadcrumb puts them under that list.
const actions: Record<string, { title: string; parent: string; href: string }> =
  {
    "/investments/import": {
      title: "Importar notas de corretagem",
      parent: "Investimentos",
      href: "/investments",
    },
  }

const titles: Record<string, string> = {
  "/investments": "Investimentos",
  "/evolution": "Evolução",
  "/guarantees": "Garantias",
  "/liquidity": "Liquidez",
  "/allocation": "Alocação",
  "/portfolios": "Portfólios",
  "/investment-platforms": "Plataformas",
  "/taxes": "Imposto de renda",
  "/taxes/annual": "Imposto de renda",
  "/settings": "Configurações",
}

function PortfolioSelect({
  switcher,
}: {
  switcher: NonNullable<WalletSwitcher>
}) {
  return (
    <Select
      // One select per list: the header keeps this one between pages, and a
      // value missing from the list at hand (a year, "Todos") would make it
      // choose another by itself.
      key={switcher.options.map((option) => option.value).join()}
      value={switcher.selected}
      items={switcher.options}
      onValueChange={(value) => {
        if (value) switcher.onSelect(value)
      }}
    >
      <SelectTrigger
        size="sm"
        aria-label={switcher.label ?? "Portfólio"}
        className="max-w-64 border-transparent px-1.5 font-normal text-foreground shadow-none hover:bg-muted dark:bg-transparent"
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent align="start" alignItemWithTrigger={false}>
        {switcher.options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export function SiteHeader() {
  const pathname = usePathname()
  const { isMobile, open, openMobile } = useSidebar()
  const {
    investment: published,
    wallet,
    taxPortfolio,
    parent,
    scope,
  } = useInvestmentNavigation()
  // Pages under the wallet: an investment's details and the closed positions.
  const isInvestment =
    isDetailPath(pathname) || pathname === "/investments/closed"
  // The wallet publishes its switcher only when there is more than one
  // portfolio; with a single one the breadcrumb stays a plain "Investimentos".
  // The closed positions list publishes the same switcher.
  // The income tax page publishes its year the same way.
  const switcher =
    pathname === "/investments" ||
    pathname === "/evolution" ||
    pathname === "/guarantees" ||
    pathname === "/liquidity" ||
    pathname === "/allocation" ||
    pathname in taxSections
      ? wallet
      : null
  const closedSwitcher = pathname === "/investments/closed" ? wallet : null
  // While a page under the wallet loads, show where it was opened from.
  const investment = published?.path === pathname ? published : null
  const crumbs = investment ? (investment.trail ?? []) : parent

  return (
    <header className="flex min-h-14 shrink-0 items-center gap-2 border-b px-4 py-3">
      <SidebarTrigger
        className="-ml-1"
        aria-expanded={isMobile ? openMobile : open}
      />
      <Separator
        orientation="vertical"
        className="mr-2 data-vertical:h-4 data-vertical:self-auto"
      />
      <Breadcrumb className="min-w-0">
        <BreadcrumbList className="flex-nowrap">
          <BreadcrumbItem className={isInvestment ? "" : "hidden md:block"}>
            <BreadcrumbLink render={<Link href="/" />}>Cotinga</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator
            className={isInvestment ? "" : "hidden md:block"}
          />
          {isInvestment ? (
            <>
              <BreadcrumbItem>
                <BreadcrumbLink
                  render={
                    <Link href={investment?.walletHref ?? "/investments"} />
                  }
                >
                  Investimentos
                </BreadcrumbLink>
              </BreadcrumbItem>
              {closedSwitcher ? (
                <>
                  <BreadcrumbSeparator />
                  <BreadcrumbItem>
                    <PortfolioSelect switcher={closedSwitcher} />
                  </BreadcrumbItem>
                </>
              ) : null}
              {(closedSwitcher ? [] : crumbs).map((crumb) => (
                <Fragment key={crumb.href}>
                  <BreadcrumbSeparator />
                  <BreadcrumbItem className="min-w-0">
                    <BreadcrumbLink
                      render={<Link href={crumb.href} />}
                      className="truncate"
                    >
                      {crumb.name}
                    </BreadcrumbLink>
                  </BreadcrumbItem>
                </Fragment>
              ))}
              {investment ? (
                <>
                  <BreadcrumbSeparator />
                  <BreadcrumbItem>
                    <BreadcrumbPage>{investment.ticker}</BreadcrumbPage>
                  </BreadcrumbItem>
                </>
              ) : null}
            </>
          ) : switcher ? (
            <>
              <BreadcrumbItem
                aria-current={taxSections[pathname] ? undefined : "page"}
              >
                {titles[pathname]}
              </BreadcrumbItem>
              {taxSections[pathname] ? (
                <>
                  <BreadcrumbSeparator />
                  <BreadcrumbItem aria-current="page">
                    {taxSections[pathname]}
                  </BreadcrumbItem>
                </>
              ) : null}
              {taxSections[pathname] && taxPortfolio ? (
                <>
                  <BreadcrumbSeparator />
                  <BreadcrumbItem>
                    <PortfolioSelect switcher={taxPortfolio} />
                  </BreadcrumbItem>
                </>
              ) : null}
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <PortfolioSelect switcher={switcher} />
              </BreadcrumbItem>
            </>
          ) : actions[pathname] ? (
            <>
              <BreadcrumbItem>
                <BreadcrumbLink
                  render={
                    <Link
                      href={`${actions[pathname].href}${scope.portfolioId ? `?portfolio_id=${scope.portfolioId}` : ""}`}
                    />
                  }
                >
                  {actions[pathname].parent}
                </BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbPage>{actions[pathname].title}</BreadcrumbPage>
              </BreadcrumbItem>
            </>
          ) : (
            <BreadcrumbItem>
              <BreadcrumbPage>
                {titles[pathname] ??
                  (isUnderDetailSegment(pathname)
                    ? "Detalhes do investimento"
                    : "Investimentos")}
              </BreadcrumbPage>
            </BreadcrumbItem>
          )}
        </BreadcrumbList>
      </Breadcrumb>
      <HiddenValuesToggle className="-mr-1 ml-auto shrink-0" />
    </header>
  )
}
