/** Formats the 14 digits of a CNPJ as 00.000.000/0000-00. */
export function formatCnpj(value: string | null | undefined) {
  const digits = (value ?? "").replace(/\D/g, "")
  if (digits.length !== 14) return value ?? ""
  return digits.replace(
    /^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/,
    "$1.$2.$3/$4-$5"
  )
}
