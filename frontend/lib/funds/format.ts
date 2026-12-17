import type { FundProduct, FundRegime, FundDetails } from "@/lib/api"
import { quantityFormat } from "@/lib/investments/format"

/** The tax tables: a fund's own, or the one chosen for a pension plan. */
export const regimeLabels: Record<FundRegime, string> = {
  long_term: "Longo prazo",
  short_term: "Curto prazo",
  equity: "Ações",
  regressive: "Regressiva",
  progressive: "Progressiva",
}

/** A fund's tables, in the order the select offers them. */
export const fundRegimes: FundRegime[] = ["long_term", "short_term", "equity"]

export const pensionRegimes: {
  value: FundRegime
  label: string
  detail: string
}[] = [
  {
    value: "regressive",
    label: "Regressiva",
    detail:
      "35% até 2 anos de cada aporte, caindo 5 pontos a cada 2 anos até 10% depois de 10 anos.",
  },
  {
    value: "progressive",
    label: "Progressiva",
    detail:
      "15% retido no resgate; a declaração anual ajusta pela tabela do IR.",
  },
]

/** "Aplicação" in a fund, "Aporte" in a pension plan. */
export function movementLabel(
  type: "subscription" | "redemption",
  product: FundProduct
) {
  if (type === "redemption") return "Resgate"
  return product === "pension" ? "Aporte" : "Aplicação"
}

export const quotas = (value: string | number) =>
  `${quantityFormat.format(Number(value))} ${Number(value) === 1 ? "cota" : "cotas"}`

/**
 * Pension: every plan it had, from the contributions ("PGBL · Regressiva"),
 * also once closed, when no lot is left.
 */
export function planLabels(data: FundDetails) {
  return [
    ...new Set(
      data.movements.flatMap((item) =>
        item.movement_type === "subscription" &&
        item.pension_plan &&
        item.tax_regime
          ? [`${item.pension_plan} · ${regimeLabels[item.tax_regime]}`]
          : []
      )
    ),
  ]
}
