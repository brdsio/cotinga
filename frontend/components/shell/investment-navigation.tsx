"use client"

import { createContext, useContext, useState, type ReactNode } from "react"

export type Crumb = { name: string; href: string }

type Context = {
  /** Pathname of the page that published this, to tell it from a stale one. */
  path: string
  ticker: string
  walletHref: string
  /** Crumbs between "Investimentos" and the page: the portfolio, with several,
   * and "Encerrados" for a sold-out investment. */
  trail?: Crumb[]
} | null
/** Portfolio being viewed and which wallet list it belongs to, for the menu. */
export type WalletScope = {
  portfolioId?: number
  section: "open" | "closed"
}
/** Seletor que a página publica para o breadcrumb: o portfólio da
 * carteira, ou o ano do imposto de renda (`label` nomeia o campo). */
export type WalletSwitcher = {
  label?: string
  options: { value: string; label: string }[]
  selected: string
  onSelect: (value: string) => void
} | null
const Navigation = createContext<{
  investment: Context
  setInvestment: (value: Context) => void
  wallet: WalletSwitcher
  setWallet: (value: WalletSwitcher) => void
  /** The taxpayer's portfolio on the income tax pages, beside the year. */
  taxPortfolio: WalletSwitcher
  setTaxPortfolio: (value: WalletSwitcher) => void
  /**
   * Crumbs the next page under the wallet starts from while it loads, set by
   * the page that links to it (the wallet, the closed positions). Without
   * them the breadcrumb would shrink to "Investimentos" and grow back.
   */
  parent: Crumb[]
  setParent: (value: Crumb[]) => void
  scope: WalletScope
  setScope: (value: WalletScope) => void
}>({
  investment: null,
  setInvestment: () => {},
  wallet: null,
  setWallet: () => {},
  taxPortfolio: null,
  setTaxPortfolio: () => {},
  parent: [],
  setParent: () => {},
  scope: { section: "open" },
  setScope: () => {},
})

export function InvestmentNavigationProvider({
  children,
}: {
  children: ReactNode
}) {
  const [investment, setInvestment] = useState<Context>(null)
  const [wallet, setWallet] = useState<WalletSwitcher>(null)
  const [taxPortfolio, setTaxPortfolio] = useState<WalletSwitcher>(null)
  const [parent, setParent] = useState<Crumb[]>([])
  const [scope, setScope] = useState<WalletScope>({ section: "open" })
  return (
    <Navigation
      value={{
        investment,
        setInvestment,
        wallet,
        setWallet,
        taxPortfolio,
        setTaxPortfolio,
        parent,
        setParent,
        scope,
        setScope,
      }}
    >
      {children}
    </Navigation>
  )
}
export function useInvestmentNavigation() {
  return useContext(Navigation)
}
