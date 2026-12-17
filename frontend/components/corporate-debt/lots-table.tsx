"use client"

import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Change, Money, Percent } from "@/components/shared/figure"
import { taxRate } from "@/lib/investments/format"
import type { CorporateDebtDetails } from "@/lib/api"
import { corporateUnits, corporateQuantity } from "@/lib/corporate-debt/format"
import { historyDate } from "@/lib/investments/history"
import { sumDecimals } from "@/lib/investments/position-summary"

export function LotsTable({
  data,
  accountName,
  multipleAccounts,
}: {
  data: CorporateDebtDetails
  accountName: (id: number) => string
  multipleAccounts: boolean
}) {
  const cell = "text-right tabular-nums whitespace-normal align-top"
  const secondary = "block text-sm text-muted-foreground"
  const headers = [
    "Valor investido",
    "Valor bruto",
    "Rendimento",
    "Juros recebidos",
    ...(data.exempt ? [] : ["IR estimado"]),
    "Valor líquido",
  ]
  const units = (value: string) =>
    `${corporateQuantity.format(Number(value))} ${corporateUnits(data.product, Number(value))}`
  return (
    <Table>
      <TableCaption className="sr-only">
        Compras em carteira, com o valor e o imposto estimado de cada uma
      </TableCaption>
      <TableHeader>
        <TableRow>
          <TableHead scope="col">Compra</TableHead>
          {headers.map((label) => (
            <TableHead key={label} scope="col" className="text-right">
              {label}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.lots.map((lot) => (
          <TableRow key={lot.movement_id}>
            <TableHead
              scope="row"
              className="h-auto py-2 align-top whitespace-normal"
            >
              <span className="block">{historyDate(lot.date)}</span>
              {multipleAccounts ? (
                <span className={`${secondary} font-normal`}>
                  {accountName(lot.investment_account_id)}
                </span>
              ) : null}
            </TableHead>
            <TableCell className={cell}>
              <Money value={lot.cost} currency="BRL" />
              <span className={secondary}>
                a <Money value={lot.price} currency="BRL" unit />
              </span>
            </TableCell>
            <TableCell className={cell}>
              <Money value={lot.market_value} currency="BRL" />
              <span className={secondary}>{units(lot.quantity)}</span>
            </TableCell>
            <TableCell className={cell}>
              <Change amount={lot.gain} currency="BRL" />
              {lot.gain_percentage != null ? (
                <span className={secondary}>
                  <Percent ratio={lot.gain_percentage} />
                </span>
              ) : null}
            </TableCell>
            <TableCell className={cell}>
              {Number(lot.received) > 0 ? (
                <Money value={lot.received} currency="BRL" />
              ) : (
                <>
                  <span aria-hidden="true">—</span>
                  <span className="sr-only">Nada recebido</span>
                </>
              )}
            </TableCell>
            {data.exempt ? null : (
              <TableCell className={cell}>
                <Money value={lot.tax} currency="BRL" />
                <span className={secondary}>
                  {taxRate(lot.rate)} · {lot.rate_bracket}
                </span>
              </TableCell>
            )}
            <TableCell className={`${cell} font-medium`}>
              <Money value={lot.net_value} currency="BRL" />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
      {data.lots.length > 1 ? (
        <TableFooter>
          <TableRow>
            <TableHead scope="row" className="h-auto py-2">
              Total
            </TableHead>
            <TableCell className={cell}>
              <Money value={data.summary.cost} currency="BRL" />
            </TableCell>
            <TableCell className={cell}>
              <Money value={data.summary.market_value} currency="BRL" />
            </TableCell>
            <TableCell className={cell}>
              <Change amount={data.summary.unrealized} currency="BRL" />
            </TableCell>
            <TableCell className={cell}>
              <Money
                value={sumDecimals(data.lots.map((lot) => lot.received))}
                currency="BRL"
              />
            </TableCell>
            {data.exempt ? null : (
              <TableCell className={cell}>
                <Money value={data.summary.tax} currency="BRL" />
              </TableCell>
            )}
            <TableCell className={`${cell} font-medium`}>
              <Money value={data.summary.net_value} currency="BRL" />
            </TableCell>
          </TableRow>
        </TableFooter>
      ) : null}
    </Table>
  )
}
