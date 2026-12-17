import type { BankMovement } from "@/lib/api"

export const movementNames: Record<BankMovement["movement_type"], string> = {
  application: "Aplicação",
  redemption: "Resgate",
  full_redemption: "Resgate total",
}
