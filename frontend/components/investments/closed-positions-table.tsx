"use client"

import { TableCell, TableHead, TableRow } from "@/components/ui/table"
import {
  groupRowProps,
  rowClassName,
  PositionNameCell,
  PositionsDataTable,
  type PositionTableColumn,
} from "@/components/investments/positions-data-table"
import type { ClosedPosition } from "@/lib/api"
import type { ClosedSort } from "@/lib/investments/context"
import {
  compareDecimalValues,
  sumDecimals,
} from "@/lib/investments/position-summary"
import { Money, Percent, ResultChange } from "@/components/shared/figure"
import { historyDate } from "@/lib/investments/history"

const columns = [
  { field: "ticker", label: "Ativo" },
  { field: "opened_on", label: "Abertura" },
  { field: "closed_on", label: "Fechamento" },
  { field: "result", label: "Resultado" },
] as const satisfies readonly PositionTableColumn<ClosedField>[]
type ClosedField = ClosedSort["field"]
const distributionsColumn = {
  field: "distributions",
  label: "Proventos",
} as const satisfies PositionTableColumn<ClosedField>
const taxesColumn = {
  field: "taxes",
  label: "Imposto",
} as const satisfies PositionTableColumn<ClosedField>

/**
 * "Proventos" only with a listed asset, "Imposto" (IR, IOF and come-cotas
 * withheld) only with a fund or pension plan.
 */
function closedColumns(positions: ClosedPosition[]) {
  return [
    ...columns,
    ...(positions.some((item) => item.taxes == null)
      ? [distributionsColumn]
      : []),
    ...(positions.some((item) => item.taxes != null) ? [taxesColumn] : []),
  ]
}

const noDistributions = (
  <>
    <span aria-hidden="true">—</span>
    <span className="sr-only">Sem proventos</span>
  </>
)
const noTaxes = (
  <>
    <span aria-hidden="true">—</span>
    <span className="sr-only">Sem imposto retido</span>
  </>
)

/** Taxes withheld by the closed funds, or null when there is none. */
export function closedTaxes(positions: ClosedPosition[]) {
  const taxed = positions.flatMap((item) =>
    item.taxes != null ? [item.taxes] : []
  )
  return taxed.length ? sumDecimals(taxed) : null
}

function sortClosed(positions: ClosedPosition[], sort: ClosedSort) {
  const sign = sort.direction === "ascending" ? 1 : -1
  return [...positions].sort((left, right) => {
    const a = left[sort.field] ?? "0"
    const b = right[sort.field] ?? "0"
    const order =
      sort.field === "ticker" ||
      sort.field === "opened_on" ||
      sort.field === "closed_on"
        ? a.localeCompare(b, "pt-BR")
        : compareDecimalValues(a, b)
    return order * sign || left.ticker.localeCompare(right.ticker, "pt-BR")
  })
}

/** A group's row: the sums of its titles, from the first opening to the
 * last closing. Its return is the result over what was invested. */
function mergeClosed(rows: ClosedPosition[], name: string): ClosedPosition {
  const sum = (field: "purchases" | "sales" | "result" | "distributions") =>
    sumDecimals(rows.map((item) => item[field]))
  const taxed = rows.some((item) => item.taxes != null)
  return {
    ...rows[0],
    instrument_id: -rows[0].instrument_id,
    ticker: name,
    opened_on: rows.map((item) => item.opened_on).sort()[0],
    closed_on: rows
      .map((item) => item.closed_on)
      .sort()
      .at(-1)!,
    purchases: sum("purchases"),
    sales: sum("sales"),
    result: sum("result"),
    distributions: sum("distributions"),
    taxes: taxed ? closedTaxes(rows) : null,
    average_purchase_price: null,
    average_sale_price: null,
    result_percentage: null,
    short: false,
  }
}

export function ClosedPositionsTable({
  positions,
  detailsHref,
  sort,
  onSort,
}: {
  positions: ClosedPosition[]
  detailsHref: (item: ClosedPosition) => string
  sort: ClosedSort
  onSort: (sort: ClosedSort) => void
}) {
  return (
    <PositionsDataTable
      positions={positions}
      columns={closedColumns(positions)}
      caption="Encerrados"
      sort={sort}
      onSort={onSort}
      sortRows={(rows) => sortClosed(rows, sort)}
      groupOf={(item) =>
        item.group_key && item.group_name
          ? { key: item.group_key, name: item.group_name }
          : null
      }
      mergeGroup={mergeClosed}
      renderRow={(item, visible, display) => (
        <TableRow
          data-instrument-id={
            display?.kind === "group" ? undefined : item.instrument_id
          }
          key={item.instrument_id}
          {...groupRowProps(display, rowClassName)}
        >
          {visible.map((field) => {
            if (field === "ticker")
              return (
                <PositionNameCell
                  key={field}
                  href={detailsHref(item)}
                  label={item.ticker}
                  memberLabel={item.group_member_name}
                  display={display}
                />
              )
            if (field === "opened_on" || field === "closed_on")
              return (
                <TableCell key={field} className="text-right tabular-nums">
                  {historyDate(item[field])}
                </TableCell>
              )
            // Over what opened the position: the purchase, or the sale of a
            // short.
            const base = Number(item.short ? item.sales : item.purchases)
            return (
              <TableCell key={field} className="text-right tabular-nums">
                {field === "result" ? (
                  <ResultChange
                    amount={item.result}
                    distributions={
                      item.taxes != null ? null : item.distributions
                    }
                    taxes={item.taxes}
                    currency={item.currency}
                  />
                ) : item[field] == null ? (
                  noTaxes
                ) : field === "distributions" && Number(item[field]) === 0 ? (
                  noDistributions
                ) : (
                  <Money value={item[field]} currency={item.currency} />
                )}
                {field === "result" && item.result_percentage != null ? (
                  // Time-weighted: the same as the investment's page.
                  <span className="mt-0.5 block text-sm text-muted-foreground">
                    <Percent ratio={item.result_percentage} />
                  </span>
                ) : field === "result" && base > 0 ? (
                  <span className="mt-0.5 block text-sm text-muted-foreground">
                    <Percent ratio={Number(item.result) / base} />
                  </span>
                ) : null}
              </TableCell>
            )
          })}
        </TableRow>
      )}
      renderTotals={(rows, visible) => {
        const brl = rows.every((item) => item.currency === "BRL")
        return (
          <TableRow>
            {visible.map((field) => {
              if (field === "ticker")
                return (
                  <TableHead key={field} scope="row">
                    Total
                  </TableHead>
                )
              if (field === "opened_on" || field === "closed_on")
                return (
                  <TableCell key={field}>
                    <span className="sr-only">Sem total</span>
                  </TableCell>
                )
              const total = !brl
                ? null
                : field === "taxes"
                  ? closedTaxes(rows)
                  : sumDecimals(rows.map((item) => item[field]))
              return (
                <TableCell key={field} className="text-right tabular-nums">
                  {field === "result" ? (
                    <ResultChange
                      amount={total}
                      distributions={
                        brl && rows.some((item) => item.taxes == null)
                          ? sumDecimals(rows.map((item) => item.distributions))
                          : null
                      }
                      taxes={brl ? closedTaxes(rows) : null}
                      currency="BRL"
                    />
                  ) : total == null ? (
                    "Indisponível"
                  ) : field === "taxes" && Number(total) === 0 ? (
                    noTaxes
                  ) : field === "distributions" && Number(total) === 0 ? (
                    noDistributions
                  ) : (
                    <Money value={total} currency="BRL" />
                  )}
                </TableCell>
              )
            })}
          </TableRow>
        )
      }}
    />
  )
}
