// The Treasury sells hundredths of a bond.
export const bondQuantity = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 8,
})
export const bonds = (value: string | number) =>
  `${bondQuantity.format(Number(value))} ${Number(value) === 1 ? "título" : "títulos"}`
