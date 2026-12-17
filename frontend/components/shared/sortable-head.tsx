"use client"

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react"
import { TableHead } from "@/components/ui/table"

export type SortDirection = "ascending" | "descending"

/** Column header that sorts the table; the first column is left-aligned. */
export function SortableHead({
  label,
  column,
  active,
  direction,
  onSort,
}: {
  label: string
  /** Position of the column among the visible ones. */
  column: number
  active: boolean
  direction: SortDirection
  onSort: () => void
}) {
  const first = column === 0
  const Icon = active
    ? direction === "ascending"
      ? ArrowUp
      : ArrowDown
    : ArrowUpDown
  return (
    <TableHead
      scope="col"
      aria-sort={active ? direction : undefined}
      className={first ? "" : "text-right tabular-nums"}
    >
      <button
        type="button"
        className={`group inline-flex items-center gap-1 rounded-sm py-2 outline-none focus-visible:ring-2 focus-visible:ring-ring ${first ? "" : "flex-row-reverse"} ${active ? "text-foreground" : ""}`}
        aria-label={`${label}: ordenar em ordem ${active && direction === "ascending" ? "decrescente" : "crescente"}`}
        onClick={onSort}
      >
        {label}
        <Icon
          aria-hidden="true"
          className={`size-3.5 text-muted-foreground ${active ? "" : "invisible group-hover:visible group-focus-visible:visible"}`}
        />
      </button>
    </TableHead>
  )
}
