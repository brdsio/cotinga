// Exact decimal input arithmetic only. The server validates and persists the flow.
const scale = BigInt(100000000)
function units(value: string): bigint | null {
  if (!/^\d+(?:\.\d{0,8})?$/.test(value)) return null
  const [whole, fraction = ""] = value.split(".")
  return BigInt(whole) * scale + BigInt(fraction.padEnd(8, "0"))
}
export function receiptInputValue(value: string): string {
  const match = /^(\d+)\.(\d{8})(\d)\d*$/.exec(value)
  if (!match) return value
  const [, whole, fraction, next] = match
  const rounded =
    BigInt(whole + fraction) + (Number(next) >= 5 ? BigInt(1) : BigInt(0))
  return formatUnits(rounded)
}

function formatUnits(result: bigint): string {
  const fraction = (result % scale)
    .toString()
    .padStart(8, "0")
    .replace(/0+$/, "")
  return `${result / scale}${fraction ? `.${fraction}` : ""}`
}

export function subtractReceiptValues(left: string, right: string): string {
  const a = units(left),
    b = units(right)
  if (a == null || b == null || a < b) return ""
  return formatUnits(a - b)
}
