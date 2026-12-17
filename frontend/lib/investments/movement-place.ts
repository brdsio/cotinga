import type { InvestmentAccount, PortfolioItem } from "@/lib/api"

/** Where a movement goes: a portfolio and a platform (investment account). */
export type Place = { portfolioId: number; accountId: number }

/** The holdings of an instrument as the server lists them, as places. */
export function placesOf(
  holdings:
    { portfolio_id: number; investment_account_id: number }[] | null | undefined
): Place[] {
  return (holdings ?? []).map((item) => ({
    portfolioId: item.portfolio_id,
    accountId: item.investment_account_id,
  }))
}

export const placeKey = (item: Place) => `${item.portfolioId}:${item.accountId}`

/** Whether the place is the one the form holds (as the selects' strings). */
export const isPlace = (item: Place, portfolioId: string, accountId: string) =>
  String(item.portfolioId) === portfolioId &&
  String(item.accountId) === accountId

/** The choice to keep when the choices change: the one chosen, if still
 * offered; the only one, when there is just one; else none. */
export function settleChoice<T>(
  choices: T[],
  kept: (item: T) => boolean
): T | null {
  if (choices.length === 1) return choices[0]
  return choices.find(kept) ?? null
}

export const accountLabel = (item: InvestmentAccount) =>
  item.nickname
    ? `${item.institution?.name ?? "Conta"} · ${item.nickname}`
    : (item.institution?.name ?? "Conta sem instituição")

/** Choices in more than one portfolio: each label names its portfolio too. */
export const severalPortfolios = (choices: Place[] | null | undefined) =>
  new Set(choices?.map((item) => item.portfolioId)).size > 1

/** "Portfólio · Plataforma" (the portfolio only among several). */
export function placeLabel(
  item: Place,
  portfolios: PortfolioItem[],
  accounts: InvestmentAccount[],
  withPortfolio: boolean
): string {
  const account = accounts.find((entry) => entry.id === item.accountId)
  return [
    withPortfolio
      ? portfolios.find((entry) => entry.id === item.portfolioId)?.name
      : null,
    account ? accountLabel(account) : "Plataforma não disponível",
  ]
    .filter(Boolean)
    .join(" · ")
}

export const placeChoiceLabel = (withPortfolio: boolean) =>
  withPortfolio ? "Portfólio e plataforma" : "Plataforma"

/** The request that saves a movement: PATCH on the one being edited, with
 * its version; POST for a new one, with the key that makes a retry safe. */
export function movementRequest(
  path: string,
  editing: { id: number; version: number } | undefined,
  submissionId: string
) {
  return editing
    ? {
        path: `${path}/${editing.id}`,
        method: "PATCH" as const,
        identity: { version: editing.version },
      }
    : {
        path,
        method: "POST" as const,
        identity: { submission_id: submissionId },
      }
}

/** Where the form opens: the movement's place, then the page's, then the
 * only choice; "" when there is a choice to make. */
export function openingPlace(
  movement: { portfolio_id: number; investment_account_id: number } | undefined,
  context: { portfolioId?: number | null; accountId?: number | null },
  portfolios: { id: number }[],
  accounts: { id: number }[]
) {
  return {
    portfolioId: String(
      movement?.portfolio_id ??
        context.portfolioId ??
        (portfolios.length === 1 ? portfolios[0].id : "")
    ),
    accountId: String(
      movement?.investment_account_id ??
        context.accountId ??
        (accounts.length === 1 ? accounts[0].id : "")
    ),
  }
}
