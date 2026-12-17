"use client"

import { type ReactNode } from "react"
import { categoryKinds } from "@/lib/reports/income-tax"
import { instrumentUnit } from "@/lib/investments/terminology"
import { quantityFormat } from "@/lib/investments/format"

export const BRL = "BRL"
export const numeric = "text-right tabular-nums"

export function Dash({ label }: { label: string }) {
  return (
    <>
      <span aria-hidden="true">—</span>
      <span className="sr-only">{label}</span>
    </>
  )
}

/** Fixed column widths: the columns stay put from one year to the next. */
export function Widths({ percent }: { percent: number[] }) {
  return (
    <colgroup>
      {percent.map((width, index) => (
        <col key={index} style={{ width: `${width}%` }} />
      ))}
    </colgroup>
  )
}

export function Secondary({ children }: { children: ReactNode }) {
  return <span className="block text-sm text-muted-foreground">{children}</span>
}

export function units(category: string, quantity: string) {
  return `${quantityFormat.format(Number(quantity))} ${instrumentUnit(categoryKinds[category], Number(quantity) !== 1)}`
}

/** A tax page for a year and the taxpayer's portfolio, once chosen. */
export function taxHref(
  path: string,
  year: number,
  portfolioId: number | undefined,
  month?: string
) {
  const query = new URLSearchParams({ year: String(year) })
  if (portfolioId) query.set("portfolio_id", String(portfolioId))
  if (month) query.set("month", month)
  return `${path}?${query}`
}
