const KINDS: Record<string, string> = {
  STOCK: "Ação",
  FII: "Fundo Imobiliário",
  FIAGRO: "Fiagro",
  FI_INFRA: "FI-Infra",
  FIP_IE: "FIP-IE",
  ETF: "ETF",
  BDR: "BDR",
  BDR_ETF: "BDR de ETF",
  FUND: "Fundo de Investimento",
  PENSION_FUND: "Previdência",
  GOVERNMENT_BOND: "Tesouro Direto",
  BANK_DEPOSIT: "Depósito bancário",
  BANK_SECURITY: "Letra bancária",
  DEBENTURE: "Debênture",
  SECURITIZED: "Certificado de recebíveis",
}

/** What the asset is, first in the detail's subtitle ("Ação", "Previdência"). */
export function instrumentKind(kind: string | null | undefined) {
  return kind ? (KINDS[kind] ?? null) : null
}

export function instrumentUnit(
  kind: string | null | undefined,
  plural = false
) {
  if (kind === "STOCK") return plural ? "ações" : "ação"
  if (
    kind === "FII" ||
    kind === "FIAGRO" ||
    kind === "FI_INFRA" ||
    kind === "FIP_IE" ||
    kind === "ETF" ||
    kind === "FUND" ||
    kind === "PENSION_FUND"
  )
    return plural ? "cotas" : "cota"
  if (kind === "BDR" || kind === "BDR_ETF") return plural ? "BDRs" : "BDR"
  if (
    kind === "GOVERNMENT_BOND" ||
    kind === "BANK_DEPOSIT" ||
    kind === "BANK_SECURITY" ||
    kind === "DEBENTURE" ||
    kind === "SECURITIZED"
  )
    return plural ? "títulos" : "título"
  return plural ? "unidades" : "unidade"
}
