"use client"

import type { ReactNode } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { Button } from "@/components/ui/button"
import { quantityFormat } from "@/lib/investments/format"
import { instrumentUnit } from "@/lib/investments/terminology"
import {
  distributionStates,
  eventLabels,
  eventSources,
  historyDate,
  type EventOriginSource,
  type InvestmentEvent,
  unitsChanged,
} from "@/lib/investments/history"

type Row = [string, ReactNode]

// How each source dates its record.
const sourceDate: Record<string, string> = {
  yahoo: "consultado em",
  b3_notice: "publicado em",
  cvm_report: "referência de",
  fnet_notice: "enviado em",
  b3_cash: "consultado em",
}

function sourceHeading(item: EventOriginSource) {
  const day =
    item.source === "yahoo"
      ? item.retrieved_at?.slice(0, 10)
      : item.reference_date
  return day
    ? `${item.label} · ${sourceDate[item.source] ?? "de"} ${historyDate(day)}`
    : item.label
}

function Rows({ rows }: { rows: Row[] }) {
  return (
    <dl className="grid gap-2 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="grid grid-cols-[minmax(0,1fr)_auto] gap-4">
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="min-w-0 text-right break-words tabular-nums">
            {value}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/**
 * The event's amount first, then the few rows that explain it. Dates other
 * than the one in the dialog's subtitle, the record's original units and
 * where the data came from stay under "Mais detalhes".
 */
export function InvestmentEventDetails({
  event,
  accountName,
  portfolioName,
  showAccount = false,
  currency = "BRL",
  instrumentType,
  adjustments = [],
}: {
  event: InvestmentEvent
  accountName: (id: number) => string
  /** Only with two or more portfolios, as in the breadcrumb. */
  portfolioName?: (id: number) => string
  /** When the dialog's subtitle does not already name the platform. */
  showAccount?: boolean
  currency?: string
  instrumentType?: string | null
  /** Quantity events that turned the record's units into today's. */
  adjustments?: InvestmentEvent[]
}) {
  const { investmentMoney } = useMoney()
  const money = (value: string | null | undefined, unit = false) =>
    investmentMoney(value, event.currency ?? currency, unit)
  const quantity = (value: string | null | undefined) =>
    quantityFormat.format(Number(value))
  const units = instrumentUnit(instrumentType, true)
  const changed = unitsChanged(event)
  const isDividend = event.type === "dividend"

  // As in the receipt and trade forms: the parts, then the total under a rule.
  let total: { label: string; value: string } | null = null
  const rows: Row[] = []
  const details: Row[] = []
  const notices: string[] = []

  if (showAccount && event.investment_account_id)
    rows.push(["Plataforma", accountName(event.investment_account_id)])

  if (event.trade_id) {
    rows.push(
      [
        `${quantity(event.adjusted_quantity ?? event.quantity)} ${units} a ${money(event.adjusted_unit_price ?? event.unit_price, true)}`,
        // Display only, as in the trade form; the total comes from the server.
        money(String(Number(event.quantity) * Number(event.unit_price))),
      ],
      ["Custos", money(event.fees)]
    )
    total = {
      label: event.type === "sell" ? "Receita líquida" : "Desembolso total",
      value: money(event.amount),
    }
    if (changed)
      details.push([
        "Na operação",
        `${quantity(event.quantity)} ${units} a ${money(event.unit_price, true)}`,
      ])
  } else if (event.status) {
    const withheld = Number(event.withholding ?? 0) !== 0
    const perShare = money(
      event.adjusted_amount_per_share ?? event.amount_per_share,
      true
    )
    const calculated = event.calculated_gross_amount ?? event.gross_amount
    rows.push([
      event.eligible_quantity == null
        ? `Quantidade não confirmada a ${perShare}`
        : `${quantity(event.adjusted_quantity ?? event.eligible_quantity)} ${units} a ${perShare}`,
      money(calculated),
    ])
    const corrected =
      event.net_amount != null &&
      event.gross_amount != null &&
      calculated != null &&
      Number(event.gross_amount) !== Number(calculated)
    if (corrected) rows.push(["Bruto registrado", money(event.gross_amount)])
    if (!isDividend || withheld)
      rows.push([
        event.tax_treatment === "estimated"
          ? "IR retido (estimativa)"
          : "IR retido",
        money(event.withholding),
      ])
    // A dividend without withholding is its gross: one line says it all.
    if (!isDividend || withheld || corrected)
      total = {
        label:
          event.tax_treatment === "source_amount_without_tax_estimate" &&
          !event.manual_override
            ? "Valor contabilizado (fonte)"
            : "Valor líquido",
        value: money(event.net_amount),
      }

    if (event.origin && !event.origin.type_confirmed)
      notices.push("Tipo e IR não confirmados.")
    if (event.manual_override) notices.push("Corrigido manualmente.")
    else if (event.status === "unconfirmed" || event.status === "needs_review")
      notices.push(`${distributionStates[event.status]}.`)
    if (event.pending_reason) notices.push(event.pending_reason)

    details.push([
      "Data-com",
      event.eligibility_date
        ? historyDate(event.eligibility_date)
        : event.ex_date
          ? "Posição anterior à data-ex"
          : "Não confirmada",
    ])
    if (changed)
      details.push([
        "Na data-com",
        event.eligible_quantity == null
          ? `${money(event.amount_per_share, true)} por ${instrumentUnit(instrumentType)}`
          : `${quantity(event.eligible_quantity)} ${units} a ${money(event.amount_per_share, true)}`,
      ])
    details.push(["Pagamento", historyDate(event.payment_date)])
    details.push(
      event.recognition_basis === "ex_date_convention"
        ? [
            "Contabilizado em",
            `${historyDate(event.received_date)}, na data-ex`,
          ]
        : ["Recebido em", historyDate(event.received_date)]
    )
  } else if (event.type !== "distribution_gap") {
    rows.push([
      "Proporção",
      event.ratio_numerator && event.ratio_denominator
        ? `${quantity(event.ratio_denominator)} para ${quantity(event.ratio_numerator)}`
        : "Não informada",
    ])
    // What the event did to the position, in the units of its day.
    if (
      !event.market_only &&
      event.quantity_before != null &&
      event.quantity_after != null
    )
      rows.push([
        "Quantidade",
        `${quantity(event.quantity_before)} para ${quantity(event.quantity_after)} ${units}`,
      ])
  }

  // Oldest first: the order in which the units changed.
  const adjustedBy = changed
    ? [...adjustments].sort((a, b) =>
        (a.date ?? "").localeCompare(b.date ?? "")
      )
    : []
  if (
    event.receipt_account_id &&
    event.receipt_account_id !== event.investment_account_id
  )
    details.push([
      "Conta de recebimento",
      accountName(event.receipt_account_id),
    ])
  if (event.portfolio_id && portfolioName)
    details.push(["Portfólio", portfolioName(event.portfolio_id)])
  if (event.type === "distribution_gap")
    details.push(["Fonte", "Cotações oficiais da B3"])
  else if (event.source && !event.origin)
    details.push([
      "Fonte do evento",
      eventSources[event.source] ?? event.source,
    ])

  if (event.type === "distribution_gap")
    notices.push(
      event.marker_text
        ? `A B3 registrou neste pregão uma data ex de ${event.marker_text}, mas nenhuma fonte trouxe ${event.quantity_gap ? "a proporção" : "o valor"}. Confira no extrato da corretora.`
        : "A B3 registrou uma data ex para o papel neste pregão, mas nenhuma fonte trouxe o evento. Pode ser um provento, um desdobramento, uma bonificação ou um direito de subscrição. Confira no extrato da corretora."
    )
  if (event.tax_warning) notices.push(event.tax_warning)
  if (event.superseded)
    notices.push(
      "Um documento oficial substituiu este evento. Sua correção do recebimento continua valendo; revise-a."
    )

  const sources = event.origin?.sources ?? []
  return (
    <div className="grid gap-4">
      {rows.length || total ? (
        <div className="grid gap-3">
          {rows.length ? <Rows rows={rows} /> : null}
          {/* The total reads like the parts; only the rule sets it apart. */}
          {total ? (
            <div className="border-t pt-3">
              <Rows rows={[[total.label, total.value]]} />
            </div>
          ) : null}
        </div>
      ) : null}
      {notices.map((text) => (
        <p key={text} className="text-sm text-muted-foreground">
          {text}
        </p>
      ))}
      {event.note ? (
        <p className="text-sm whitespace-pre-wrap">{event.note}</p>
      ) : null}
      {details.length || adjustedBy.length || sources.length ? (
        <details className="text-sm">
          <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
            Mais detalhes
          </summary>
          <div className="mt-3 grid gap-6">
            {details.length || adjustedBy.length ? (
              <div className="grid gap-2">
                {details.length ? <Rows rows={details} /> : null}
                {adjustedBy.length ? (
                  <dl className="grid gap-1">
                    <dt className="text-muted-foreground">Ajustada por</dt>
                    {adjustedBy.map((item) => (
                      <dd
                        key={item.id}
                        className="grid grid-cols-[minmax(0,1fr)_auto] gap-4"
                      >
                        {/* Quantity events always carry their ratio (database check). */}
                        <span>
                          {eventLabels[item.type] ?? item.type} de{" "}
                          {quantity(item.ratio_denominator)} para{" "}
                          {quantity(item.ratio_numerator)}
                        </span>
                        <span className="text-right tabular-nums">
                          {historyDate(item.date)}
                        </span>
                      </dd>
                    ))}
                  </dl>
                ) : null}
              </div>
            ) : null}
            {sources.length ? (
              <section
                className="grid gap-3"
                aria-labelledby={`origin-${event.id}`}
              >
                <h3 id={`origin-${event.id}`} className="font-medium">
                  Origem dos dados
                </h3>
                <ol className="grid gap-3">
                  {sources.map((item, index) => (
                    <li
                      key={`${item.source}-${item.document_id ?? index}`}
                      className="grid gap-1"
                    >
                      <span>
                        {index + 1}. {sourceHeading(item)}
                      </span>
                      <span className="text-muted-foreground">
                        {item.detail}
                      </span>
                      {item.document_id || item.url ? (
                        <span className="flex flex-wrap gap-x-4">
                          {item.document_id ? (
                            <Button
                              variant="link"
                              className="h-auto p-0"
                              nativeButton={false}
                              render={
                                <a
                                  href={`/api/source-documents/${item.document_id}`}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                />
                              }
                            >
                              Abrir documento
                            </Button>
                          ) : null}
                          {item.url ? (
                            <Button
                              variant="link"
                              className="h-auto p-0"
                              nativeButton={false}
                              render={
                                <a
                                  href={item.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                />
                              }
                            >
                              Ver na fonte
                            </Button>
                          ) : null}
                        </span>
                      ) : null}
                    </li>
                  ))}
                </ol>
              </section>
            ) : null}
          </div>
        </details>
      ) : null}
    </div>
  )
}
