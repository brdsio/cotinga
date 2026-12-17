"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { AlertTriangle } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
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
import { PageHeader } from "@/components/shared/page-header"
import { useInvestmentNavigation } from "@/components/shell/investment-navigation"
import type { IncomeTax, PortfolioItem, TaxNotice } from "@/lib/api"
import {
  defaultMonth,
  isActive,
  salesByTreatment,
} from "@/lib/reports/income-tax"
import { investmentPath } from "@/lib/asset-routes"
import { useChosenPortfolio } from "@/hooks/use-chosen-portfolio"
import { historyDate } from "@/lib/investments/history"
import { sumDecimals } from "@/lib/investments/position-summary"
import {
  BRL,
  numeric,
  Widths,
  taxHref,
} from "@/components/reports/income-tax-parts"
import { MonthDetail, MonthRow } from "@/components/reports/income-tax-month"
import { AnnualReturn } from "@/components/reports/income-tax-annual"

function TickerList({ items }: { items: TaxNotice[] }) {
  const chosen = useChosenPortfolio()
  return items.map((item, index) => (
    <span key={item.instrument_id}>
      {index ? ", " : ""}
      <Link
        href={investmentPath(item, chosen)}
        className="underline underline-offset-4"
      >
        {item.ticker}
      </Link>
    </span>
  ))
}

function Notices({ data }: { data: IncomeTax }) {
  const failed = data.unverified.reduce((sum, item) => sum + item.count, 0)
  return (
    <>
      {data.unclassified.length ? (
        <Alert>
          <AlertTriangle aria-hidden="true" />
          <AlertDescription>
            <p>
              Sem o tipo do ativo não há alíquota, e{" "}
              <TickerList items={data.unclassified} />{" "}
              {data.unclassified.length === 1 ? "ficou" : "ficaram"} fora do
              cálculo.
            </p>
          </AlertDescription>
        </Alert>
      ) : null}
      {failed ? (
        <Alert>
          <AlertTriangle aria-hidden="true" />
          <AlertDescription>
            <p>
              {failed === 1
                ? "Uma operação deste ano não foi confirmada pela B3 e entra no cálculo como foi registrada:"
                : `${failed} operações deste ano não foram confirmadas pela B3 e entram no cálculo como foram registradas:`}{" "}
              <TickerList items={data.unverified} />.
            </p>
          </AlertDescription>
        </Alert>
      ) : null}
    </>
  )
}

function Method({ data }: { data: IncomeTax }) {
  return (
    <details className="text-sm">
      <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
        Sobre o cálculo
      </summary>
      <ul className="mt-3 grid list-disc gap-2 pl-5 text-muted-foreground">
        <li>
          Cada portfólio é um CPF, com isenção, prejuízos e DARF próprios. Num
          portfólio, todas as plataformas são o mesmo CPF: o custo médio de cada
          ativo soma as compras de todas elas, com custos e taxas.
        </li>
        <li>
          Day trade é compra e venda do mesmo ativo no mesmo dia e na mesma
          plataforma. Paga 20%, e seu prejuízo só compensa ganho de day trade.
        </li>
        <li>
          Ações, ETF e BDR pagam 15% e compensam prejuízos entre si. O ganho com
          ações é isento no mês em que as vendas de ações somam até R$
          20.000,00; o prejuízo desse mês continua compensável.
        </li>
        <li>
          FII e Fiagro pagam 20% e só compensam prejuízos de FII e Fiagro. ETF é
          tratado como de renda variável.
        </li>
        <li>
          O IRRF das notas abate o imposto do mês e o que sobra passa para os
          meses seguintes do mesmo ano. DARF abaixo de R$ 10,00 é somado ao do
          mês seguinte e vence no último dia útil do mês seguinte ao da
          apuração.
        </li>
        <li>
          Bonificações entram com custo zero, porque o valor atribuído pela
          empresa não está nas fontes do app; isso aumenta o ganho apurado.
          {data.bonuses.length ? (
            <>
              {" "}
              Neste ano:{" "}
              {data.bonuses
                .map((item) => `${item.ticker} em ${historyDate(item.day)}`)
                .join(", ")}
              .
            </>
          ) : null}
        </li>
        <li>
          Proventos usam os valores recebidos registrados no app, na data de
          pagamento.
        </li>
      </ul>
    </details>
  )
}

export function IncomeTaxView({
  data,
  portfolios,
  initialMonth,
}: {
  data: IncomeTax
  portfolios: PortfolioItem[]
  initialMonth?: string
}) {
  const chosen = useChosenPortfolio()
  useTaxSwitchers(data, portfolios, "/taxes")
  const months = data.months.filter(isActive)
  const [selected, setSelected] = useState(
    initialMonth && months.some((month) => month.month === initialMonth)
      ? initialMonth
      : defaultMonth(months)
  )
  const month = months.find((item) => item.month === selected)
  const select = (value: string) => {
    setSelected(value)
    window.history.replaceState(
      null,
      "",
      taxHref("/taxes", data.year, chosen, value.slice(5, 7))
    )
  }
  return (
    <div className="grid min-w-0 gap-8">
      <PageHeader
        title="DARF"
        description="Imposto apurado mês a mês e o DARF a pagar."
      />
      <Notices data={data} />
      <section aria-label="Meses do ano" className="grid min-w-0 gap-4">
        <Table className="min-w-3xl table-fixed">
          <TableCaption className="sr-only">
            Imposto de {data.year}: vendas, resultado, imposto e DARF de cada
            mês
          </TableCaption>
          <Widths percent={[12, 14, 15, 14, 12, 10, 12, 11]} />
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Mês</TableHead>
              <TableHead scope="col" className="text-right">
                Vendas isentas
              </TableHead>
              <TableHead scope="col" className="text-right">
                Vendas tributáveis
              </TableHead>
              <TableHead scope="col" className="text-right">
                Resultado
              </TableHead>
              <TableHead scope="col" className="text-right">
                IR devido
              </TableHead>
              <TableHead scope="col" className="text-right">
                IRRF
              </TableHead>
              <TableHead scope="col" className="text-right">
                DARF
              </TableHead>
              <TableHead scope="col" className="text-right">
                Vencimento
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.months.map((item) => (
              <MonthRow
                key={item.month}
                month={item}
                selected={item.month === selected}
                onSelect={() => select(item.month)}
              />
            ))}
          </TableBody>
          <TableFooter>
            <TableRow>
              <TableHead scope="row">Total</TableHead>
              {[
                sumDecimals(
                  data.months.map((item) => salesByTreatment(item).exempt)
                ),
                sumDecimals(
                  data.months.map((item) => salesByTreatment(item).taxable)
                ),
              ].map((value, index) => (
                <TableCell key={index} className={numeric}>
                  <Money value={value} currency={BRL} />
                </TableCell>
              ))}
              <TableCell className={numeric}>
                <Change
                  amount={sumDecimals(data.months.map((item) => item.result))}
                  currency={BRL}
                />
              </TableCell>
              {[
                data.months.map((item) => item.tax),
                data.months.map((item) => item.withholding_used),
                data.months.map((item) => item.darf),
              ].map((values, index) => (
                <TableCell key={index} className={numeric}>
                  <Money value={sumDecimals(values)} currency={BRL} />
                </TableCell>
              ))}
              <TableCell className={numeric}>
                <span className="sr-only">Sem total</span>
              </TableCell>
            </TableRow>
          </TableFooter>
        </Table>
        {month ? <MonthDetail month={month} /> : null}
      </section>
      <Method data={data} />
    </div>
  )
}

/** The taxpayer's portfolio (with several) and the year in the breadcrumb,
 *  like the wallet's portfolio; switching either stays on the same page. */
function useTaxSwitchers(
  data: IncomeTax,
  portfolios: PortfolioItem[],
  path: string
) {
  const router = useRouter()
  const { setWallet, setTaxPortfolio, setParent, setScope } =
    useInvestmentNavigation()
  const chosen = useChosenPortfolio()
  useEffect(() => {
    setParent([])
    setScope({ portfolioId: chosen, section: "open" })
  }, [chosen, setParent, setScope])
  useEffect(() => {
    setWallet({
      label: "Ano",
      options: [...data.years]
        .reverse()
        .map((year) => ({ value: String(year), label: String(year) })),
      selected: String(data.year),
      onSelect: (value) => router.push(taxHref(path, Number(value), chosen)),
    })
    return () => setWallet(null)
  }, [data.year, data.years, chosen, path, router, setWallet])
  useEffect(() => {
    if (portfolios.length < 2) return
    setTaxPortfolio({
      label: "Portfólio",
      options: portfolios.map((item) => ({
        value: String(item.id),
        label: item.name,
      })),
      selected: String(data.portfolio_id),
      // Another person, same year: the comparison most often wanted.
      onSelect: (value) => router.push(taxHref(path, data.year, Number(value))),
    })
    return () => setTaxPortfolio(null)
  }, [data.portfolio_id, data.year, portfolios, path, router, setTaxPortfolio])
}

export function AnnualReturnView({
  data,
  portfolios,
}: {
  data: IncomeTax
  portfolios: PortfolioItem[]
}) {
  useTaxSwitchers(data, portfolios, "/taxes/annual")
  return (
    <div className="grid min-w-0 gap-8">
      <PageHeader
        title="Declaração anual"
        description={`Ano-calendário ${data.year}, declaração entregue em ${data.year + 1}.`}
      />
      <Notices data={data} />
      <AnnualReturn data={data} />
    </div>
  )
}
