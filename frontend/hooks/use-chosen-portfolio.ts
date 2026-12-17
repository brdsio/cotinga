"use client"

import { useSearchParams } from "next/navigation"
import { positiveId } from "@/lib/investments/context"

/**
 * The portfolio the investor chose, from the address (`?portfolio_id=…`);
 * without one, "Todos". The pages per CPF (Garantias, Imposto de renda) show
 * the first portfolio then, which is not a choice: the links out of them
 * must not carry it.
 */
export function useChosenPortfolio() {
  return positiveId(useSearchParams()?.get("portfolio_id") ?? undefined)
}
