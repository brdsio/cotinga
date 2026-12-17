"use client"

import { Figure } from "@/components/shared/figure"
import { useHiddenValues, useMoney } from "@/components/shell/hidden-values"
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { MONTHS } from "@/components/reports/portfolio-risk"
import type { YearFlows } from "@/lib/reports/portfolio-evolution"

const BRL = "BRL"

const oneDigit = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
  signDisplay: "exceptZero",
})

/**
 * "+7,4", "−0,5", "+1.234,5": thousands of reais with one decimal place, the
 * unit in the note under the table. Fourteen columns of reais with cents
 * would not fit the page; the full value shows on hover.
 */
function compact(value: number) {
  return value === 0 ? "0" : oneDigit.format(value / 1e3).replace(/^-/, "−")
}

function Value({ value }: { value: number | null }) {
  if (value == null)
    return (
      <>
        <span aria-hidden="true">—</span>
        <span className="sr-only">Sem dados</span>
      </>
    )
  return <Amount value={value} />
}

function Amount({ value }: { value: number }) {
  const hidden = useHiddenValues()
  const { investmentChange } = useMoney()
  if (hidden) return <>••••</>
  return (
    <Figure
      short={compact(value)}
      full={investmentChange(String(value), null, BRL)}
    />
  )
}

/**
 * The money side of the monthly returns table: by year, the change of the
 * market value and the purchases minus sales of each month, the year and
 * since the start. Latest year first.
 */
export function MonthlyFlowsTable({ years }: { years: YearFlows[] }) {
  return (
    <section aria-labelledby="flows-title" className="grid min-w-0 gap-4">
      <h2 id="flows-title" className="text-lg font-medium">
        Patrimônio mês a mês
      </h2>
      <Table>
        <TableCaption className="sr-only">
          O que os investimentos renderam e as aplicações menos os resgates, em
          milhares de reais, mês a mês, no ano e acumulados desde o início, por
          ano.
        </TableCaption>
        <TableHeader>
          <TableRow>
            <TableHead scope="col" className="pl-0">
              Ano
            </TableHead>
            {[...MONTHS, "No ano", "Acumulado"].map((label) => (
              <TableHead scope="col" key={label} className="px-1.5 text-right">
                {label}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        {years.map((year) => {
          const rows = [
            {
              key: "change",
              label: "Variação do patrimônio",
              values: year.change,
            },
            {
              key: "flows",
              label: "Aplicações e resgates",
              values: year.flows,
            },
          ]
          return (
            <TableBody key={year.year} className="border-b last:border-0">
              <TableRow className="border-0">
                <TableHead
                  scope="colgroup"
                  colSpan={15}
                  className="h-auto pt-3 pb-1 pl-0 font-medium"
                >
                  {year.year}
                </TableHead>
              </TableRow>
              {rows.map((row, index) => (
                <TableRow
                  key={row.key}
                  className={index < rows.length - 1 ? "border-0" : undefined}
                >
                  <TableHead
                    scope="row"
                    className="h-auto min-w-24 py-1.5 pl-0 font-normal whitespace-normal text-muted-foreground"
                  >
                    {row.label}
                  </TableHead>
                  {row.values.map((value, column) => (
                    <TableCell
                      key={column}
                      className="px-1.5 py-1.5 text-right tabular-nums"
                    >
                      <Value value={value} />
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          )
        })}
      </Table>
      <p className="text-sm text-muted-foreground">
        Valores em milhares de reais. Variação do patrimônio é o que os
        investimentos renderam no mês, sem as aplicações e os resgates,
        proventos incluídos. Aplicações e resgates são as compras menos as
        vendas do mês; proventos e come-cotas ficam de fora.
      </p>
    </section>
  )
}
