import type { Position } from "@/lib/api"

const timeZone = "America/Sao_Paulo"
const date = new Intl.DateTimeFormat("pt-BR", { timeZone })
const time = new Intl.DateTimeFormat("pt-BR", {
  timeZone,
  hour: "2-digit",
  minute: "2-digit",
})

export function quoteReference(position: Position, now = new Date()) {
  const day = position.last_trading_date
    ? new Date(`${position.last_trading_date}T12:00:00-03:00`)
    : null
  // Corporate debt has no market price here: its own references.
  if (position.asset_class === "corporate_bond")
    return {
      label: day ? `Curva da compra, ${date.format(day)}` : "Curva da compra",
      detail:
        "O preço pago levado pela taxa até o vencimento, não o preço de mercado.",
    }
  if (position.asset_class === "securitized_credit")
    return {
      label: day ? `Valor de ${date.format(day).slice(3)}` : "Preço pago",
      detail: day
        ? "Valor por certificado, remarcado uma vez por mês."
        : "Ainda sem valor depois da compra: vale o preço pago.",
    }
  if (position.current_price == null) {
    const reference = position.last_trading_date
    if (!reference)
      return {
        label: "Data indisponível",
        detail: "Último fechamento disponível, sem data de referência.",
      }
    const day = new Date(`${reference}T12:00:00-03:00`)
    if (Number.isNaN(day.getTime()))
      return {
        label: "Data indisponível",
        detail: "Data do fechamento inválida.",
      }
    return {
      label: `Fechamento, ${date.format(day)}`,
      detail: "Último fechamento disponível. A data corresponde ao pregão.",
    }
  }
  if (!position.current_price_time)
    return {
      label: "Data indisponível",
      detail: "Preço intradiário sem horário de referência disponível.",
    }
  const timestamp = position.current_price_time
  // The API sends every instant with its zone; without one the browser
  // would read it as its own local time, so it is not guessed.
  const reference = new Date(timestamp)
  if (
    !/(Z|[+-]\d{2}:?\d{2})$/i.test(timestamp) ||
    Number.isNaN(reference.getTime())
  )
    return {
      label: "Data indisponível",
      detail: "Horário da cotação inválido.",
    }
  const sameDay = date.format(reference) === date.format(now)
  return {
    label: `${sameDay ? "Hoje" : date.format(reference)}, ${time.format(reference)}`,
    detail: `Preço intradiário de ${date.format(reference)}, ${time.format(reference)} (horário de Brasília).${quoteChecked(position, now)}`,
  }
}

/** When the price of the moment was last asked for: " Consultado hoje às
 * 14:35." Nothing without a valid instant (the API sends it with its zone). */
function quoteChecked(position: Position, now: Date) {
  const checked = position.current_price_updated_at
  if (!checked || !/(Z|[+-]\d{2}:?\d{2})$/i.test(checked)) return ""
  const instant = new Date(checked)
  if (Number.isNaN(instant.getTime())) return ""
  const when =
    date.format(instant) === date.format(now)
      ? `hoje às ${time.format(instant)}`
      : `em ${date.format(instant)}, ${time.format(instant)}`
  return ` Consultado ${when}.`
}
