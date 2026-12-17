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
import {
  Change,
  Money,
  Percent,
  moneyOrUnavailable,
} from "@/components/shared/figure"
import { taxRate } from "@/lib/investments/format"
import type { GovernmentBondDetails, BondLot } from "@/lib/api"
import { historyDate } from "@/lib/investments/history"
import { sumDecimals } from "@/lib/investments/position-summary"
import { bonds } from "@/lib/government-bonds/format"

/** One row per purchase still held: its tax bracket and custody fee. */
export function LotsTable({
  data,
  accountName,
  multipleAccounts,
}: {
  data: GovernmentBondDetails
  accountName: (id: number) => string
  multipleAccounts: boolean
}) {
  const pays = data.coupons || data.installments
  const total = (pick: (lot: BondLot) => string | null) =>
    data.lots.some((lot) => pick(lot) == null)
      ? null
      : sumDecimals(data.lots.map((lot) => pick(lot)!))
  // Secondary lines wrap: a bracket ("de 361 a 720 dias") is longer than its value.
  const cell = "text-right tabular-nums whitespace-normal align-top"
  const secondary = "block text-sm text-muted-foreground"
  const headers = [
    "Valor investido",
    "Valor bruto",
    "Rendimento",
    ...(pays
      ? [data.installments ? "Parcelas recebidas" : "Cupons recebidos"]
      : []),
    "IR estimado",
    "Taxa de custódia",
    "Valor líquido",
  ]
  return (
    <Table>
      <TableCaption className="sr-only">
        Compras em carteira, com o imposto e a taxa de custódia estimados de
        cada uma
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
        {data.lots.map((lot) => {
          const partial = Number(lot.cost) !== Number(lot.amount)
          return (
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
                  {partial ? (
                    <>
                      de <Money value={lot.amount} currency="BRL" /> ·{" "}
                    </>
                  ) : null}
                  a <Money value={lot.price} currency="BRL" unit />
                </span>
              </TableCell>
              <TableCell className={cell}>
                {moneyOrUnavailable(lot.market_value)}
                <span className={secondary}>{bonds(lot.quantity)}</span>
              </TableCell>
              <TableCell className={cell}>
                <Change amount={lot.gain} currency="BRL" />
                {lot.gain_percentage != null ? (
                  <span className={secondary}>
                    <Percent ratio={lot.gain_percentage} />
                  </span>
                ) : null}
              </TableCell>
              {pays ? (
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
              ) : null}
              <TableCell className={cell}>
                {moneyOrUnavailable(lot.tax)}
                {lot.rate != null ? (
                  <span className={secondary}>
                    {taxRate(lot.rate)} · {lot.rate_bracket}
                    {Number(lot.iof ?? 0) > 0 ? (
                      <>
                        {" "}
                        · IOF <Money value={lot.iof!} currency="BRL" />
                      </>
                    ) : null}
                  </span>
                ) : null}
              </TableCell>
              <TableCell className={cell}>
                {moneyOrUnavailable(lot.custody)}
              </TableCell>
              <TableCell className={`${cell} font-medium`}>
                {moneyOrUnavailable(lot.net_value)}
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
      {data.lots.length > 1 ? (
        <TableFooter>
          <TableRow>
            <TableHead scope="row" className="h-auto py-2">
              Total
            </TableHead>
            <TableCell className={cell}>
              {moneyOrUnavailable(total((lot) => lot.cost))}
            </TableCell>
            <TableCell className={cell}>
              {moneyOrUnavailable(total((lot) => lot.market_value))}
              <span className={secondary}>{bonds(data.summary.quantity)}</span>
            </TableCell>
            <TableCell className={cell}>
              <Change amount={total((lot) => lot.gain)} currency="BRL" />
            </TableCell>
            {pays ? (
              <TableCell className={cell}>
                {moneyOrUnavailable(total((lot) => lot.received))}
              </TableCell>
            ) : null}
            <TableCell className={cell}>
              {moneyOrUnavailable(total((lot) => lot.tax))}
            </TableCell>
            <TableCell className={cell}>
              {moneyOrUnavailable(total((lot) => lot.custody))}
            </TableCell>
            <TableCell className={`${cell} font-medium`}>
              {moneyOrUnavailable(total((lot) => lot.net_value))}
            </TableCell>
          </TableRow>
        </TableFooter>
      ) : null}
    </Table>
  )
}
