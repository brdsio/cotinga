"use client"

import { useMemo, useState, type ReactNode } from "react"

import { TablePagination } from "@/components/shared/table-pagination"
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { historyDate } from "@/lib/investments/history"

const PAGE_SIZE = 50

export type ChartDataColumn<Row> = {
  label: string
  /** Through `useMoney()`, as on screen: hidden amounts stay hidden here. */
  value: (row: Row) => ReactNode
}

type ChartDataProps<Row> = {
  /** What the data is of, after "Ver dados": "da cota". */
  of: string
  caption: string
  columns: ChartDataColumn<Row>[]
  /** Oldest first, as drawn; built only once the table is open. */
  rows: () => Row[]
  /** After the date: "Posição zerada". */
  note?: (row: Row) => string | null
}

function ChartDataTable<Row extends { date: string }>({
  caption,
  columns,
  rows,
  note,
}: ChartDataProps<Row>) {
  const [page, setPage] = useState(0)
  const all = useMemo(() => rows().reverse(), [rows])
  const pages = Math.max(1, Math.ceil(all.length / PAGE_SIZE))
  // A shorter period may leave fewer pages than the one being read.
  const current = Math.min(page, pages - 1)
  return (
    <div className="mt-3 grid min-w-0 gap-3">
      <div
        role="group"
        aria-label={caption}
        // Scrolls, so the keyboard has to reach it.
        tabIndex={0}
        className="max-h-80 overflow-auto rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <Table>
          <TableCaption>{caption}</TableCaption>
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Data</TableHead>
              {columns.map((column) => (
                <TableHead
                  key={column.label}
                  scope="col"
                  className="text-right"
                >
                  {column.label}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {all
              .slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)
              .map((row) => {
                const extra = note?.(row)
                return (
                  <TableRow key={row.date}>
                    <TableHead scope="row">
                      {historyDate(row.date)}
                      {extra ? ` · ${extra}` : ""}
                    </TableHead>
                    {columns.map((column) => (
                      <TableCell
                        key={column.label}
                        className="text-right tabular-nums"
                      >
                        {column.value(row)}
                      </TableCell>
                    ))}
                  </TableRow>
                )
              })}
          </TableBody>
        </Table>
      </div>
      {pages > 1 ? (
        <div className="flex flex-wrap items-center justify-end gap-4">
          <TablePagination
            label={caption}
            page={current}
            pages={pages}
            onPage={setPage}
          />
        </div>
      ) : null}
    </div>
  )
}

/**
 * "Ver dados" under a time series: the same numbers as a table, latest day
 * first, 50 at a time. Closed, it builds nothing: a long history is
 * thousands of rows.
 */
export function ChartData<Row extends { date: string }>(
  props: ChartDataProps<Row>
) {
  const [open, setOpen] = useState(false)
  return (
    <details
      className="min-w-0 text-sm"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary className="w-fit cursor-pointer rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
        Ver dados<span className="sr-only"> {props.of}</span>
      </summary>
      {open ? <ChartDataTable {...props} /> : null}
    </details>
  )
}
