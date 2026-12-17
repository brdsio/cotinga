import type { AssetClass, InvestmentClass } from "@/lib/api"

/**
 * Where an investment lives. Every investment's details page is
 * `/investments/[id]`, whatever its class: an instrument's id is unique
 * across classes, and the page asks the API which class it is
 * (`/api/investments/{id}`). The API has one segment per asset class,
 * `/api/<segment>/...`: the details (`/{id}`), the operations
 * (`/movements`, `/movements/{id}`) and the class's lookups (`/search`,
 * `/available`, `/quote`).
 */
export type ApiSegment = InvestmentClass["segment"]

export const API_SEGMENTS: Record<AssetClass, ApiSegment> = {
  // B3: stocks, FIIs, Fiagros, ETFs and BDRs.
  equity: "listed",
  // Funds and pension plans (CVM).
  fund: "funds",
  // Tesouro Direto.
  government_bond: "government-bonds",
  // CDB, RDB, LC, LCI, LCA and LCD.
  private_credit: "bank-securities",
  // Debentures, CRI and CRA.
  corporate_bond: "corporate-debt",
  securitized_credit: "corporate-debt",
}

export const detailPath = (instrumentId: number) =>
  `/investments/${instrumentId}`

/** Where an investment's details live, in the portfolio being viewed. */
export const investmentPath = (
  item: { instrument_id: number },
  portfolioId?: number
) =>
  `${detailPath(item.instrument_id)}${portfolioId ? `?portfolio_id=${portfolioId}` : ""}`

/** An investment's details page. */
export const isDetailPath = (pathname: string) =>
  /^\/investments\/\d+$/.test(pathname)

/** Under the investments, but none of their lists: a details page, or one
 *  that failed to load (a bad id). "/investments/closed" and
 *  "/investments/import" have their own titles and are looked up before. */
export const isUnderDetailSegment = (pathname: string) =>
  pathname.startsWith("/investments/")
