"use client"

import Link from "next/link"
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
import { Change, Money } from "@/components/shared/figure"
import type { TaxMonth } from "@/lib/api"
import {
  isActive,
  salesByTreatment,
  isZero,
  magnitude,
  monthName,
  poolLabels,
  poolNames,
  rate,
} from "@/lib/reports/income-tax"
import { investmentPath } from "@/lib/asset-routes"
import { useChosenPortfolio } from "@/hooks/use-chosen-portfolio"
import { historyDate } from "@/lib/investments/history"
import {
  BRL,
  numeric,
  Dash,
  Widths,
  Secondary,
  units,
} from "@/components/reports/income-tax-parts"

export function MonthRow({
  month,
  selected,
  onSelect,
}: {
  month: TaxMonth
  selected: boolean
  onSelect: () => void
}) {
  const name = monthName(month.month)
  const sales = salesByTreatment(month)
  const amount = (value: string, empty: string) =>
    isZero(value) ? (
      <Dash label={empty} />
    ) : (
      <Money value={value} currency={BRL} />
    )
  return (
    <TableRow data-state={selected ? "selected" : undefined}>
      <TableHead scope="row" className="font-normal">
        {isActive(month) ? (
          <button
            type="button"
            aria-pressed={selected}
            aria-controls="income-tax-month"
            onClick={onSelect}
            className="rounded-sm font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
          >
            {name}
          </button>
        ) : (
          <span className="text-muted-foreground">{name}</span>
        )}
      </TableHead>
      <TableCell className={numeric}>
        {amount(sales.exempt, "Sem vendas isentas")}
      </TableCell>
      <TableCell className={numeric}>
        {amount(sales.taxable, "Sem vendas tributáveis")}
      </TableCell>
      <TableCell className={numeric}>
        {isZero(month.result) ? (
          <Dash label="Sem resultado" />
        ) : (
          <Change amount={month.result} currency={BRL} />
        )}
        {!isZero(month.exempt_gain) ? (
          <Secondary>
            <Money value={month.exempt_gain} currency={BRL} /> isentos
          </Secondary>
        ) : null}
      </TableCell>
      <TableCell className={numeric}>
        {amount(month.tax, "Sem imposto")}
      </TableCell>
      <TableCell className={numeric}>
        {amount(month.withholding_used, "Sem IRRF")}
      </TableCell>
      <TableCell className={numeric}>
        {amount(month.darf, "Sem DARF")}
        {!isZero(month.carried) ? (
          <Secondary>
            <Money value={month.carried} currency={BRL} /> no mês seguinte
          </Secondary>
        ) : null}
      </TableCell>
      <TableCell className={numeric}>
        {month.due_date ? (
          historyDate(month.due_date)
        ) : (
          <Dash label="Sem vencimento" />
        )}
      </TableCell>
    </TableRow>
  )
}

export function MonthDetail({ month }: { month: TaxMonth }) {
  const chosen = useChosenPortfolio()
  const name = monthName(month.month)
  const year = month.month.slice(0, 4)
  const taxed = month.pools.filter((pool) => !isZero(pool.tax))
  const losses = month.pools.filter((pool) => Number(pool.result) < 0)
  const owes =
    taxed.length > 0 || !isZero(month.previous_darf) || !isZero(month.carried)
  return (
    <section
      id="income-tax-month"
      aria-labelledby="income-tax-month-title"
      className="grid min-w-0 gap-4"
    >
      <h2 id="income-tax-month-title" className="text-lg font-medium">
        {name} de {year}
      </h2>
      <div className="grid gap-1 text-sm text-muted-foreground">
        {!isZero(month.stock_sales) ? (
          // The conclusion first; the limit counts sales before costs.
          <p>
            {month.exempt
              ? "Vendas de ações isentas: "
              : "Vendas de ações tributáveis: "}
            <Money value={month.stock_sales} currency={BRL} />
            {month.exempt
              ? ", dentro do limite de R$ 20.000,00."
              : ", acima do limite de R$ 20.000,00."}
          </p>
        ) : null}
        {month.pools
          .filter(
            (pool) =>
              Number(pool.result) > 0 &&
              isZero(pool.tax) &&
              !isZero(pool.loss_used)
          )
          .map((pool) => (
            <p key={pool.pool}>
              Ganho de <Money value={pool.result} currency={BRL} /> em{" "}
              {poolNames[pool.pool]}, coberto por prejuízo de meses anteriores.
            </p>
          ))}
        {losses.map((pool) => (
          <p key={pool.pool}>
            Prejuízo de <Money value={magnitude(pool.result)} currency={BRL} />{" "}
            em {poolNames[pool.pool]}, a compensar nos meses seguintes.
          </p>
        ))}
      </div>
      {owes ? (
        <Table className="min-w-3xl table-fixed">
          <TableCaption className="sr-only">
            Imposto de {name.toLowerCase()} de {year} até o DARF
          </TableCaption>
          <Widths percent={[52, 16, 14, 18]} />
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Apuração</TableHead>
              <TableHead scope="col" className="text-right">
                Base de cálculo
              </TableHead>
              <TableHead scope="col" className="text-right">
                Alíquota
              </TableHead>
              <TableHead scope="col" className="text-right">
                Valor
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {taxed.map((pool) => (
              <TableRow key={pool.pool}>
                <TableHead scope="row" className="font-normal">
                  {poolLabels[pool.pool]}
                  {isZero(pool.loss_used) ? null : (
                    <>
                      {" · "}após compensar{" "}
                      <Money value={pool.loss_used} currency={BRL} /> de
                      prejuízo
                    </>
                  )}
                </TableHead>
                <TableCell className={numeric}>
                  <Money value={pool.taxable} currency={BRL} />
                </TableCell>
                <TableCell className={numeric}>{rate(pool.rate)}</TableCell>
                <TableCell className={numeric}>
                  <Money value={pool.tax} currency={BRL} />
                </TableCell>
              </TableRow>
            ))}
            {[
              { label: "IRRF a abater", value: month.withholding_used },
              {
                label: "Saldo dos meses anteriores",
                value: month.previous_darf,
              },
            ]
              .filter((row) => !isZero(row.value))
              .map((row) => (
                <TableRow key={row.label}>
                  <TableHead scope="row" className="font-normal">
                    {row.label}
                  </TableHead>
                  <TableCell className={numeric}>
                    <Dash label="Sem base de cálculo" />
                  </TableCell>
                  <TableCell className={numeric}>
                    <Dash label="Sem alíquota" />
                  </TableCell>
                  <TableCell className={numeric}>
                    <Money value={row.value} currency={BRL} />
                  </TableCell>
                </TableRow>
              ))}
          </TableBody>
          <TableFooter>
            <TableRow>
              <TableHead scope="row" colSpan={3}>
                {month.due_date
                  ? `DARF (código 6015) até ${historyDate(month.due_date)}`
                  : "Fica para o mês seguinte, abaixo de R$ 10,00"}
              </TableHead>
              <TableCell className={numeric}>
                <Money
                  value={month.due_date ? month.darf : month.carried}
                  currency={BRL}
                />
              </TableCell>
            </TableRow>
          </TableFooter>
        </Table>
      ) : null}
      {month.sales.length ? (
        <Table className="min-w-3xl table-fixed">
          <TableCaption className="sr-only">
            Vendas de {name.toLowerCase()} de {year}
          </TableCaption>
          <Widths percent={[16, 14, 16, 18, 18, 18]} />
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Ativo</TableHead>
              <TableHead scope="col">Data</TableHead>
              <TableHead scope="col" className="text-right">
                Quantidade
              </TableHead>
              <TableHead scope="col" className="text-right">
                Valor de venda
              </TableHead>
              <TableHead scope="col" className="text-right">
                Custo
              </TableHead>
              <TableHead scope="col" className="text-right">
                Resultado
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {month.sales.map((sale, index) => (
              <TableRow key={`${sale.instrument_id}:${index}`}>
                <TableHead scope="row" className="font-normal">
                  <Link
                    href={investmentPath(sale, chosen)}
                    className="font-medium underline-offset-4 hover:underline"
                  >
                    {sale.ticker}
                  </Link>
                  {sale.day_trade ? <Secondary>Day trade</Secondary> : null}
                </TableHead>
                <TableCell>{historyDate(sale.trade_date)}</TableCell>
                <TableCell className={numeric}>
                  {units(sale.category, sale.quantity)}
                </TableCell>
                <TableCell className={numeric}>
                  <Money value={sale.sale_value} currency={BRL} />
                </TableCell>
                <TableCell className={numeric}>
                  <Money value={sale.cost} currency={BRL} />
                </TableCell>
                <TableCell className={numeric}>
                  <Change amount={sale.result} currency={BRL} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : null}
    </section>
  )
}
