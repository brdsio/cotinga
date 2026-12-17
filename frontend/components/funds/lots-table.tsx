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
import type { FundDetails, FundLot } from "@/lib/api"
import { regimeLabels, quotas, planLabels } from "@/lib/funds/format"
import { historyDate } from "@/lib/investments/history"
import { taxRate } from "@/lib/investments/format"
import { sumDecimals } from "@/lib/investments/position-summary"

/** One row per application still held: its table, come-cotas and tax. */
export function LotsTable({
  data,
  accountName,
  multipleAccounts,
}: {
  data: FundDetails
  accountName: (id: number) => string
  multipleAccounts: boolean
}) {
  const pension = data.product === "pension"
  const multiplePlans = planLabels(data).length > 1
  const showComeCotas = data.come_cotas
  const total = (pick: (lot: FundLot) => string | null) =>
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
    ...(showComeCotas ? ["Come-cotas"] : []),
    "IR estimado",
    "Valor líquido",
  ]
  return (
    <Table>
      <TableCaption className="sr-only">
        {pension ? "Aportes" : "Aplicações"} em carteira, com a tabela do
        imposto e o imposto estimado de cada um
      </TableCaption>
      <TableHeader>
        <TableRow>
          <TableHead scope="col">{pension ? "Aporte" : "Aplicação"}</TableHead>
          {headers.map((label) => (
            <TableHead key={label} scope="col" className="text-right">
              {label}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.lots.map((lot) => {
          const redeemed = Number(lot.cost) !== Number(lot.amount)
          // The fund's table is in the IR column, and a single pension plan
          // under the title: only several plans need it on the row.
          const origin = [
            multipleAccounts ? accountName(lot.investment_account_id) : null,
            multiplePlans ? lot.pension_plan : null,
            multiplePlans
              ? (regimeLabels[lot.tax_regime] ?? lot.tax_regime_label)
              : null,
          ]
            .filter(Boolean)
            .join(" · ")
          return (
            <TableRow key={lot.movement_id}>
              <TableHead
                scope="row"
                className="h-auto py-2 align-top whitespace-normal"
              >
                <span className="block">{historyDate(lot.date)}</span>
                {origin ? (
                  <span className={`${secondary} font-normal`}>{origin}</span>
                ) : null}
              </TableHead>
              <TableCell className={cell}>
                <Money value={lot.cost} currency="BRL" />
                <span className={secondary}>
                  {redeemed ? (
                    <>
                      de <Money value={lot.amount} currency="BRL" /> ·{" "}
                    </>
                  ) : null}
                  cota de <Money value={lot.quota} currency="BRL" unit />
                </span>
              </TableCell>
              <TableCell className={cell}>
                {moneyOrUnavailable(lot.market_value)}
                <span className={secondary}>{quotas(lot.quantity)}</span>
              </TableCell>
              <TableCell className={cell}>
                <Change amount={lot.gain} currency="BRL" />
                {lot.gain_percentage != null ? (
                  <span className={secondary}>
                    <Percent ratio={lot.gain_percentage} />
                  </span>
                ) : null}
              </TableCell>
              {showComeCotas ? (
                <TableCell className={cell}>
                  {Number(lot.come_cotas_amount) > 0 ? (
                    <>
                      <Money value={lot.come_cotas_amount} currency="BRL" />
                      <span className={secondary}>
                        {quotas(lot.come_cotas_quantity)}
                      </span>
                    </>
                  ) : (
                    <>
                      <span aria-hidden="true">—</span>
                      <span className="sr-only">Sem come-cotas</span>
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
              <span className={secondary}>{quotas(data.summary.quantity)}</span>
            </TableCell>
            <TableCell className={cell}>
              <Change amount={total((lot) => lot.gain)} currency="BRL" />
            </TableCell>
            {showComeCotas ? (
              <TableCell className={cell}>
                {moneyOrUnavailable(total((lot) => lot.come_cotas_amount))}
              </TableCell>
            ) : null}
            <TableCell className={cell}>
              {moneyOrUnavailable(total((lot) => lot.tax))}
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
