// Presentation only: financial calculations stay in the backend.

/** Fraction digits shown on screen for percentages; money always shows 2. The full value is on hover. */
export const SHORT_DIGITS = 1
export const FULL_DIGITS = 2

/** Quantities show up to 8 fraction digits; format() also takes exact decimal strings. */
export const quantityFormat = new Intl.NumberFormat("pt-BR", {
  maximumFractionDigits: 8,
})

// Building a formatter costs about 100 times a format() call, and tables
// format thousands of cells: one formatter per set of options.
const formatters = new Map<string, Intl.NumberFormat>()
function numberFormat(options: Intl.NumberFormatOptions) {
  const key = JSON.stringify(options)
  let formatter = formatters.get(key)
  if (!formatter) {
    formatter = new Intl.NumberFormat("pt-BR", options)
    formatters.set(key, formatter)
  }
  return formatter
}

export function investmentMoney(
  value: string | number | null | undefined,
  currency: string,
  unit = false,
  digits = FULL_DIGITS
) {
  if (value == null) return "Não confirmado"
  const numeric = Number(value)
  // Significant sub-cent unit prices keep every digit they have.
  const subCent =
    unit && numeric !== 0 && Math.abs(numeric) < 1
      ? Math.min(
          8,
          Math.max(
            2,
            (String(value).split(".")[1] ?? "").replace(/0+$/, "").length
          )
        )
      : null
  // The typographic minus (−), as in investmentChange and investmentPercent.
  return numberFormat({
    style: "currency",
    currency,
    minimumFractionDigits: subCent == null ? digits : 2,
    maximumFractionDigits: subCent ?? digits,
  })
    .format(numeric)
    .replace(/^-/, "−")
}

export function investmentPercent(
  ratio: string | number,
  digits = FULL_DIGITS,
  signed = true
) {
  return numberFormat({
    style: "percent",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    signDisplay: signed ? "exceptZero" : "auto",
  })
    .format(Number(ratio))
    .replace(/^-/, "−")
}

export function investmentChange(
  amount: string | null,
  ratio: string | null,
  currency: string,
  digits = FULL_DIGITS
) {
  if (amount == null) return "Indisponível"
  const money = numberFormat({
    style: "currency",
    currency,
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    signDisplay: "exceptZero",
  })
    .format(Number(amount))
    .replace(/^-/, "−")
  const percent = ratio == null ? "" : investmentPercent(ratio, digits)
  return percent ? `${money} (${percent})` : money
}

/**
 * A money value while the investor hides the amounts: the currency symbol
 * stays, so the reader still knows it is money, and the digits become dots.
 */
export function hiddenMoney(currency: string) {
  const symbol =
    numberFormat({ style: "currency", currency })
      .formatToParts(0)
      .find((part) => part.type === "currency")?.value ?? currency
  return `${symbol} ••••`
}

/** An income tax rate, "22,5%": a lot's bracket on the details pages. */
export const taxRate = (rate: string) =>
  `${numberFormat({ maximumFractionDigits: 1 }).format(Number(rate) * 100)}%`
