import type { CorporateMovement } from "@/lib/api"
/** "debênture", "certificados": how the forms and history name the unit. */
export function corporateUnits(product: string, quantity: number) {
  if (product === "DEB") return quantity === 1 ? "debênture" : "debêntures"
  return quantity === 1 ? "certificado" : "certificados"
}

export const corporateQuantity = new Intl.NumberFormat("pt-BR", {
  maximumFractionDigits: 8,
})
export const movementNames: Record<CorporateMovement["movement_type"], string> =
  {
    purchase: "Compra",
    sale: "Venda",
    interest: "Juros",
    amortization: "Amortização",
  }
