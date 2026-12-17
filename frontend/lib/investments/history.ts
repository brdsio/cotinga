import type { Schema } from "@/lib/api-schema"
import { investmentPercent } from "@/lib/investments/format"
// The shapes come from the backend's history models (`npm run api:types`).
export type InvestmentHistory = Schema["HistoryResponse"]
export type InvestmentEvent = Schema["HistoryEvent"]
export type HistoryPoint = Schema["HistoryPoint"]
export type EventOrigin = Schema["HistoryOrigin"]
export type EventOriginSource = Schema["HistoryOriginSource"]
export type HistorySummary = Schema["HistorySummary"]

export const eventLabels: Record<string, string> = {
  buy: "Compra",
  sell: "Venda",
  subscription: "Aplicação",
  contribution: "Aporte",
  redemption: "Resgate",
  come_cotas: "Come-cotas",
  cash_distribution: "Provento",
  dividend: "Dividendo",
  jcp: "JCP",
  income: "Rendimento",
  split: "Desdobramento",
  reverse_split: "Grupamento",
  stock_bonus: "Bonificação",
  distribution_gap: "Possível provento não encontrado",
  coupon: "Cupom de juros",
  installment: "Parcela",
  maturity: "Vencimento",
}
/** Closing days of positions opened and zeroed on the same session (a day
 * trade): no holding to mark on the chart and no distribution to receive. */
export function sameDayClosures(events: InvestmentEvent[]): Set<string> {
  const trades = events
    .filter((event) => event.trade_id && event.date)
    // Within a day, the trade that zeroed the position comes last.
    .sort(
      (a, b) =>
        a.date!.localeCompare(b.date!) ||
        Number(!!a.position_closed) - Number(!!b.position_closed) ||
        (a.trade_id ?? 0) - (b.trade_id ?? 0)
    )
  const days = new Set<string>()
  // The trades since the last closing: one session, a buy and a sell.
  let cycle: InvestmentEvent[] = []
  for (const trade of trades) {
    cycle.push(trade)
    if (!trade.position_closed) continue
    if (
      cycle.every((item) => item.date === trade.date) &&
      cycle.some((item) => item.type === "buy") &&
      cycle.some((item) => item.type === "sell")
    )
      days.add(trade.date!)
    cycle = []
  }
  return days
}
/** Days each closed cycle lasted, by the id of the sale that zeroed it: from
 * the first trade after the previous closing. A day trade has none. */
export function closedCycleDays(events: InvestmentEvent[]) {
  const trades = events
    .filter((event) => event.trade_id && event.date)
    .sort(
      (a, b) =>
        a.date!.localeCompare(b.date!) ||
        Number(!!a.position_closed) - Number(!!b.position_closed) ||
        (a.trade_id ?? 0) - (b.trade_id ?? 0)
    )
  const days = new Map<string, number>()
  let opened: string | null = null
  for (const trade of trades) {
    opened ??= trade.date!
    if (!trade.position_closed) continue
    const held = Math.round(
      (Date.parse(`${trade.date}T12:00:00Z`) -
        Date.parse(`${opened}T12:00:00Z`)) /
        86_400_000
    )
    if (held > 0) days.set(trade.id, held)
    opened = null
  }
  return days
}
/** The event's name; a gap is named after B3's ex code when it is known. */
export function eventLabel(event: Pick<InvestmentEvent, "type" | "label">) {
  if (event.type === "distribution_gap" && event.label) return event.label
  return eventLabels[event.type] ?? event.type
}
/** Where a quantity event came from, for its details. */
export const eventSources: Record<string, string> = {
  yahoo: "Yahoo Finance",
  b3_cash: "Eventos em ações (B3)",
  b3_cotahist: "Cotações oficiais da B3, proporção pelo preço",
}
export const distributionStates = {
  received: "Contabilizado",
  receivable: "A receber",
  unconfirmed: "A confirmar",
  needs_review: "Recebimento a revisar",
}
/**
 * When the cash of a distribution arrives, named: "pagamento 20/03/2026" or
 * "a receber em 21/12/2026". Nothing when no source told the payment.
 */
export function distributionPayment(
  event: InvestmentEvent,
  today = new Date().toLocaleDateString("en-CA")
) {
  if (event.recognition === "manual" && event.received_date)
    return `recebido em ${historyDate(event.received_date)}`
  if (!event.payment_date) return null
  return event.payment_date > today
    ? `a receber em ${historyDate(event.payment_date)}`
    : `pagamento ${historyDate(event.payment_date)}`
}

/** The ex-date (where the chart marks it) and the payment, both named. */
export function distributionDates(event: InvestmentEvent, today?: string) {
  return [
    event.ex_date ? `Data-ex ${historyDate(event.ex_date)}` : null,
    distributionPayment(event, today),
  ]
    .filter(Boolean)
    .join(" · ")
}

export function historyDate(value: string | null | undefined) {
  return value
    ? new Date(`${value}T12:00:00`).toLocaleDateString("pt-BR")
    : "Não informada"
}

/** Whether a quantity event changed the units since the record's day. */
export const unitsChanged = (event: InvestmentEvent) =>
  event.unit_factor != null && Number(event.unit_factor) !== 1

/**
 * A distribution's yield on the data-com close. Two decimals, unlike other
 * percentages: one would turn 0,85% and 0,80% into the same 0,8%.
 */
export const distributionYield = (event: InvestmentEvent) =>
  event.yield == null ? null : investmentPercent(event.yield, 2, false)

/** Events that touched the investor's account: the investment history. */
export const accountEvents = (events: InvestmentEvent[]) =>
  events.filter((event) => !event.market_only)
