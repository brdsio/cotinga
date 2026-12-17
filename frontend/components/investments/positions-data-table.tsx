"use client"

import { Fragment, useId, useState, type ReactNode } from "react"
import Link from "next/link"
import { ChevronDown } from "lucide-react"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCaption,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { TooltipProvider } from "@/components/ui/tooltip"
import {
  SortableHead,
  type SortDirection,
} from "@/components/shared/sortable-head"
import { TablePagination } from "@/components/shared/table-pagination"
import { groupRows, type GroupOf } from "@/lib/investments/position-groups"
import { cn } from "@/lib/utils"

export type PositionTableColumn<Field extends string> = {
  field: Field
  label: string
}

// Both tables give their four rightmost columns these widths, in order, so
// they line up between the wallet and the closed list. A column between the
// first and those has the first of them; the first column takes the rest.
const rightColumnWidths = [11, 15, 14, 12]

function columnWidths(count: number) {
  const right = rightColumnWidths.slice(-Math.max(0, count - 1))
  const middle = Array(Math.max(0, count - 1 - right.length)).fill(
    rightColumnWidths[0]
  )
  const rest = [...middle, ...right]
  return [100 - rest.reduce((sum, width) => sum + width, 0), ...rest]
}

/** A row's cells. The height fits two lines (a value and the one under it),
 * so rows with and without a second line are the same height. */
export const rowClassName = "[&>td]:h-[58px] [&>td]:py-2 [&>td]:align-middle"

/** How a row is drawn: a group's merged row expands into its titles,
 * drawn indented under it. */
export type RowDisplay =
  | { kind: "group"; count: number; expanded: boolean; onToggle: () => void }
  | { kind: "member" }

/** A group's row toggles on a click anywhere; the button in its first cell
 * is what the keyboard and screen readers use. */
export function groupRowProps(
  display: RowDisplay | undefined,
  className: string
) {
  return display?.kind === "group"
    ? { onClick: display.onToggle, className: cn(className, "cursor-pointer") }
    : { className }
}

/** The first cell: the link to the investment's page, or a group's toggle.
 * A title under its group shows `memberLabel` (what sets it apart there). */
export function PositionNameCell({
  href,
  label,
  memberLabel,
  display,
}: {
  href: string
  label: string
  memberLabel?: string | null
  display?: RowDisplay
}) {
  const shown = display?.kind === "member" && memberLabel ? memberLabel : label
  // The chevron stays with the last word when the name wraps.
  const split = label.lastIndexOf(" ")
  return (
    <TableHead
      scope="row"
      className="h-auto py-2 align-middle whitespace-normal"
    >
      {display?.kind === "group" ? (
        <button
          type="button"
          aria-expanded={display.expanded}
          onClick={(event) => {
            // The row toggles too: once is enough.
            event.stopPropagation()
            display.onToggle()
          }}
          className="rounded-sm text-left outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          {label.slice(0, split + 1)}
          <span className="whitespace-nowrap">
            {label.slice(split + 1)}
            <span className="sr-only">, {display.count} títulos</span>
            <ChevronDown
              aria-hidden
              className={cn(
                "ml-1 inline size-4 align-[-0.2em] text-muted-foreground transition-transform motion-reduce:transition-none",
                display.expanded && "rotate-180"
              )}
            />
          </span>
        </button>
      ) : (
        <Link
          href={href}
          // The visible text stays in the name, also when the group cut it.
          aria-label={`Ver detalhes de ${label.includes(shown) ? label : `${shown}, ${label}`}`}
          className={cn(
            "rounded-sm outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring",
            // Under its group, indented.
            display?.kind === "member" && "ml-4 inline-block"
          )}
        >
          {shown}
        </Link>
      )}
    </TableHead>
  )
}

/** Shared layout, sorting and pagination for both position lists. */
export function PositionsDataTable<
  T extends { ticker: string; instrument_id: number },
  Field extends string,
>({
  positions,
  columns,
  caption,
  sort,
  onSort,
  sortRows,
  renderRow,
  renderTotals,
  groupOf,
  mergeGroup,
}: {
  positions: T[]
  columns: readonly PositionTableColumn<Field>[]
  caption: string
  sort: { field: Field; direction: SortDirection }
  onSort: (sort: { field: Field; direction: SortDirection }) => void
  sortRows: (rows: T[]) => T[]
  renderRow: (row: T, visible: Field[], display?: RowDisplay) => ReactNode
  renderTotals: (rows: T[], visible: Field[]) => ReactNode
  /** Rows of the same group (two or more) show as one, which expands. */
  groupOf?: (row: T) => GroupOf | null
  mergeGroup?: (rows: T[], name: string) => T
}) {
  const id = useId()
  const [pageSize, setPageSize] = useState(50)
  const [page, setPage] = useState(0)
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())
  const toggle = (key: string) =>
    setExpanded((current) => {
      const next = new Set(current)
      if (!next.delete(key)) next.add(key)
      return next
    })
  const fields = columns.map((c) => c.field)
  const sorted =
    groupOf && mergeGroup
      ? groupRows(positions, groupOf, mergeGroup, sortRows)
      : sortRows(positions).map((row) => ({ kind: "row" as const, row }))
  const pages = Math.max(1, Math.ceil(sorted.length / pageSize))
  // A refresh or a portfolio switch may shrink the list while on a later page.
  const current = Math.min(page, pages - 1)
  const start = current * pageSize
  const rows = sorted.slice(start, start + pageSize)
  return (
    <section aria-label={caption} className="grid min-w-0 gap-4">
      <Table className="min-w-4xl table-fixed [&_td]:px-3 [&_th]:px-3">
        <TableCaption className="sr-only">{caption}</TableCaption>
        <colgroup>
          {columnWidths(columns.length).map((width, index) => (
            <col key={columns[index].field} style={{ width: `${width}%` }} />
          ))}
        </colgroup>
        <TableHeader>
          <TableRow>
            {columns.map((column, index) => (
              <SortableHead
                key={column.field}
                label={column.label}
                column={index}
                active={sort.field === column.field}
                direction={sort.direction}
                onSort={() => {
                  onSort({
                    field: column.field,
                    direction:
                      sort.field === column.field &&
                      sort.direction === "ascending"
                        ? "descending"
                        : "ascending",
                  })
                  setPage(0)
                }}
              />
            ))}
          </TableRow>
        </TableHeader>
        <TooltipProvider>
          <TableBody>
            {rows.map((item) =>
              item.kind === "row" ? (
                renderRow(item.row, fields)
              ) : (
                <Fragment key={`group-${item.key}`}>
                  {renderRow(item.merged, fields, {
                    kind: "group",
                    count: item.rows.length,
                    expanded: expanded.has(item.key),
                    onToggle: () => toggle(item.key),
                  })}
                  {expanded.has(item.key)
                    ? item.rows.map((row) =>
                        renderRow(row, fields, { kind: "member" })
                      )
                    : null}
                </Fragment>
              )
            )}
          </TableBody>
        </TooltipProvider>
        {positions.length > 0 ? (
          <TableFooter>{renderTotals(positions, fields)}</TableFooter>
        ) : null}
      </Table>
      {/* Paging only shows up for long lists. */}
      {pages > 1 ? (
        <div className="flex flex-wrap items-center justify-end gap-4 text-sm">
          <div className="flex flex-wrap items-center gap-4">
            <div className="flex items-center gap-2">
              <Label htmlFor={`${id}-size`}>Linhas por página</Label>
              <Select
                value={String(pageSize)}
                items={[10, 20, 30, 50].map((value) => ({
                  value: String(value),
                  label: String(value),
                }))}
                onValueChange={(value) => {
                  if (value) {
                    setPageSize(Number(value))
                    setPage(0)
                  }
                }}
              >
                <SelectTrigger id={`${id}-size`} size="sm">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {[10, 20, 30, 50].map((value) => (
                    <SelectItem key={value} value={String(value)}>
                      {value}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <TablePagination
              label={caption}
              page={current}
              pages={pages}
              onPage={setPage}
            />
          </div>
        </div>
      ) : null}
    </section>
  )
}
