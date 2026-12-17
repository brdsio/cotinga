"use client"

import { type ReactNode } from "react"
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
import type { IncomeTax, TaxHolding, TaxIncome } from "@/lib/api"
import {
  incomeLabels,
  isZero,
  monthName,
  poolLabels,
  poolContents,
} from "@/lib/reports/income-tax"
import { investmentPath } from "@/lib/asset-routes"
import { useChosenPortfolio } from "@/hooks/use-chosen-portfolio"
import { corporateUnits } from "@/lib/corporate-debt/format"
import { quantityFormat } from "@/lib/investments/format"
import { sumDecimals } from "@/lib/investments/position-summary"
import {
  BRL,
  numeric,
  Dash,
  Widths,
  Secondary,
  units,
  taxHref,
} from "@/components/reports/income-tax-parts"

// Funds' quotas and Tesouro's bonds with 2 decimals, as their pages show them.
const twoDecimals = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

/** What a holding counts in, on its second line; nothing for bank titles. */
function holdingUnits(row: TaxHolding, quantity: string | null) {
  if (quantity == null) return null
  const count = Number(quantity)
  if (row.category === "fund" || row.category === "pension")
    return `${twoDecimals.format(count)} ${count === 1 ? "cota" : "cotas"}`
  if (row.category === "government_bond")
    return `${twoDecimals.format(count)} ${count === 1 ? "título" : "títulos"}`
  if (row.category === "corporate")
    return `${quantityFormat.format(count)} ${corporateUnits(row.product ?? "", count)}`
  return units(row.category, quantity)
}

/** JCP and applications: gross, withheld and net, a type column only when
 *  both are there. */
function ExclusiveTable({
  caption,
  rows,
}: {
  caption: string
  rows: TaxIncome[]
}) {
  const showKind = new Set(rows.map((row) => row.kind)).size > 1
  return (
    <Table className="min-w-3xl table-fixed">
      <TableCaption className="sr-only">{caption}</TableCaption>
      <Widths percent={showKind ? [31, 21, 16, 16, 16] : [40, 20, 20, 20]} />
      <TableHeader>
        <TableRow>
          <TableHead scope="col">Ativo</TableHead>
          {showKind ? <TableHead scope="col">Tipo</TableHead> : null}
          <TableHead scope="col" className="text-right">
            Valor bruto
          </TableHead>
          <TableHead scope="col" className="text-right">
            IR retido
          </TableHead>
          <TableHead scope="col" className="text-right">
            Valor líquido
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={`${row.instrument_id}:${row.kind}`}>
            <TableHead scope="row" className="font-normal">
              {row.ticker}
            </TableHead>
            {showKind ? <TableCell>{incomeLabels[row.kind]}</TableCell> : null}
            <TableCell className={numeric}>
              <Money value={row.gross} currency={BRL} />
            </TableCell>
            <TableCell className={numeric}>
              {row.withholding == null ? (
                "Não confirmado"
              ) : (
                <Money value={row.withholding} currency={BRL} />
              )}
            </TableCell>
            <TableCell className={numeric}>
              <Money value={row.net} currency={BRL} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
      {rows.length > 1 ? (
        <TableFooter>
          <TableRow>
            <TableHead scope="row" colSpan={showKind ? 2 : 1}>
              Total
            </TableHead>
            {[
              rows.map((row) => row.gross),
              rows.map((row) => row.withholding ?? "0"),
              rows.map((row) => row.net),
            ].map((values, index) => (
              <TableCell key={index} className={numeric}>
                <Money value={sumDecimals(values)} currency={BRL} />
              </TableCell>
            ))}
          </TableRow>
        </TableFooter>
      ) : null}
    </Table>
  )
}

function IncomeTable({
  caption,
  rows,
  extra = [],
}: {
  caption: string
  rows: TaxIncome[]
  extra?: { label: string; value: string }[]
}) {
  const total = sumDecimals([
    ...rows.map((row) => row.net),
    ...extra.map((row) => row.value),
  ])
  // A type column only when it tells rows apart.
  const showKind = new Set(rows.map((row) => row.kind)).size > 1
  const span = showKind ? 2 : 1
  return (
    <Table>
      <TableCaption className="sr-only">{caption}</TableCaption>
      <TableHeader>
        <TableRow>
          <TableHead scope="col">Ativo</TableHead>
          {showKind ? <TableHead scope="col">Tipo</TableHead> : null}
          <TableHead scope="col" className="text-right">
            Valor
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={`${row.instrument_id}:${row.kind}`}>
            <TableHead scope="row" className="font-normal">
              {row.ticker}
            </TableHead>
            {showKind ? <TableCell>{incomeLabels[row.kind]}</TableCell> : null}
            <TableCell className={numeric}>
              <Money value={row.net} currency={BRL} />
            </TableCell>
          </TableRow>
        ))}
        {extra.map((row) => (
          <TableRow key={row.label}>
            <TableHead scope="row" colSpan={span} className="font-normal">
              {row.label}
            </TableHead>
            <TableCell className={numeric}>
              <Money value={row.value} currency={BRL} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
      {rows.length + extra.length > 1 ? (
        <TableFooter>
          <TableRow>
            <TableHead scope="row" colSpan={span}>
              Total
            </TableHead>
            <TableCell className={numeric}>
              <Money value={total} currency={BRL} />
            </TableCell>
          </TableRow>
        </TableFooter>
      ) : null}
    </Table>
  )
}

function Part({
  id,
  title,
  note,
  children,
}: {
  id: string
  title: string
  note?: string
  children: ReactNode
}) {
  return (
    <section aria-labelledby={id} className="grid min-w-0 gap-3">
      <div className="grid gap-1">
        <h2 id={id} className="text-lg font-medium">
          {title}
        </h2>
        {note ? <p className="text-sm text-muted-foreground">{note}</p> : null}
      </div>
      {children}
    </section>
  )
}

/** One table per tax sheet (operações comuns, day trade, FII), every month
 *  of the year: each keeps its own loss, which offsets only its own gains. */
function poolSheets(data: IncomeTax) {
  // One table per sheet of the return, every month of the year as the
  // return asks: January's "Prejuízo anterior" is the loss from earlier
  // years. A sheet with nothing in it at all is left out.
  return (["common", "fii", "day_trade"] as const)
    .map((pool) => ({
      pool,
      rows: data.months.map((month) => {
        const item = month.pools.find((entry) => entry.pool === pool)
        return {
          month: month.month,
          result: item?.result ?? "0",
          loss_before: item?.loss_before ?? "0",
          taxable: item?.taxable ?? "0",
          loss_after: item?.loss_after ?? "0",
          tax: item?.tax ?? "0",
          withholding: item?.withholding ?? "0",
        }
      }),
    }))
    .filter((sheet) =>
      sheet.rows.some(
        (row) =>
          !isZero(row.result) ||
          !isZero(row.loss_before) ||
          !isZero(row.loss_after) ||
          !isZero(row.withholding)
      )
    )
}

type PoolSheet = ReturnType<typeof poolSheets>[number]

function PoolSheets({
  data,
  sheets,
}: {
  data: IncomeTax
  sheets: PoolSheet[]
}) {
  const year = data.year
  return (
    <div className="mt-3 grid min-w-0 gap-6">
      {sheets.map((sheet) => (
        <section
          key={sheet.pool}
          aria-labelledby={`income-tax-sheet-${sheet.pool}`}
          className="grid min-w-0 gap-2"
        >
          <h3 id={`income-tax-sheet-${sheet.pool}`} className="font-medium">
            {poolLabels[sheet.pool]}
            <span className="font-normal text-muted-foreground">
              {" · "}
              {poolContents[sheet.pool]}
            </span>
          </h3>
          <Table className="min-w-3xl table-fixed">
            <TableCaption className="sr-only">
              {poolLabels[sheet.pool]} em {year}, mês a mês
            </TableCaption>
            <Widths percent={[16, 14, 14, 14, 16, 14, 12]} />
            <TableHeader>
              <TableRow>
                <TableHead scope="col">Mês</TableHead>
                <TableHead scope="col" className="text-right">
                  Resultado
                </TableHead>
                <TableHead scope="col" className="text-right">
                  Prejuízo anterior
                </TableHead>
                <TableHead scope="col" className="text-right">
                  Base de cálculo
                </TableHead>
                <TableHead scope="col" className="text-right">
                  Prejuízo a compensar
                </TableHead>
                <TableHead scope="col" className="text-right">
                  Imposto devido
                </TableHead>
                <TableHead scope="col" className="text-right">
                  IRRF
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sheet.rows.map((row) => (
                <TableRow key={row.month}>
                  <TableHead
                    scope="row"
                    className={
                      isZero(row.result) && isZero(row.withholding)
                        ? "font-normal text-muted-foreground"
                        : "font-normal"
                    }
                  >
                    {monthName(row.month)}
                  </TableHead>
                  <TableCell className={numeric}>
                    {isZero(row.result) ? (
                      <Dash label="Sem resultado" />
                    ) : (
                      <Change amount={row.result} currency={BRL} />
                    )}
                  </TableCell>
                  {(
                    [
                      [row.loss_before, "Sem prejuízo anterior"],
                      [row.taxable, "Sem base de cálculo"],
                      [row.loss_after, "Sem prejuízo"],
                      [row.tax, "Sem imposto"],
                      [row.withholding, "Sem IRRF"],
                    ] as const
                  ).map(([value, empty]) => (
                    <TableCell key={empty} className={numeric}>
                      {isZero(value) ? (
                        <Dash label={empty} />
                      ) : (
                        <Money value={value} currency={BRL} />
                      )}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
            <TableFooter>
              <TableRow>
                <TableHead scope="row">Total de {year}</TableHead>
                <TableCell className={numeric}>
                  <Change
                    amount={sumDecimals(sheet.rows.map((row) => row.result))}
                    currency={BRL}
                  />
                </TableCell>
                <TableCell colSpan={3}>
                  <span className="sr-only">Sem total</span>
                </TableCell>
                <TableCell className={numeric}>
                  <Money
                    value={sumDecimals(sheet.rows.map((row) => row.tax))}
                    currency={BRL}
                  />
                </TableCell>
                <TableCell className={numeric}>
                  <Money
                    value={sumDecimals(
                      sheet.rows.map((row) => row.withholding)
                    )}
                    currency={BRL}
                  />
                </TableCell>
              </TableRow>
            </TableFooter>
          </Table>
        </section>
      ))}
    </div>
  )
}

export function AnnualReturn({ data }: { data: IncomeTax }) {
  const chosen = useChosenPortfolio()
  const year = data.year
  const exempt = data.incomes.filter(
    (row) =>
      row.kind === "dividend" ||
      row.kind === "income" ||
      row.kind === "exempt_fixed_income"
  )
  const exclusive = data.incomes.filter(
    (row) =>
      row.kind === "jcp" ||
      row.kind === "fixed_income" ||
      row.kind === "pension_exclusive"
  )
  const taxable = data.incomes.filter((row) => row.kind === "pension_taxable")
  const unconfirmed = exclusive.some(
    (row) => row.kind === "fixed_income" && row.withholding == null
  )
  const foreign = data.incomes.filter((row) => row.kind === "foreign")
  const exemptGains = [
    {
      label: "Ganhos em vendas de ações até R$ 20 mil no mês",
      value: data.exempt_stock_gains,
    },
    { label: "Ganhos com FI-Infra e FIP-IE", value: data.exempt_fund_gains },
  ].filter((row) => !isZero(row.value))
  const sheets = poolSheets(data)
  return (
    <>
      <Part id="income-tax-assets" title="Bens e direitos">
        {data.holdings.length ? (
          <Table className="min-w-3xl table-fixed">
            <TableCaption className="sr-only">
              Situação dos bens em 31/12/{year - 1} e 31/12/{year}, pelo custo
              de aquisição, com o grupo e o código da declaração
            </TableCaption>
            <Widths percent={[40, 30, 30]} />
            <TableHeader>
              <TableRow>
                <TableHead scope="col">Bem</TableHead>
                <TableHead scope="col" className="text-right">
                  31/12/{year - 1}
                </TableHead>
                <TableHead scope="col" className="text-right">
                  31/12/{year}
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.holdings.map((row) => (
                <TableRow key={`${row.instrument_id}:${row.code}`}>
                  <TableHead scope="row" className="h-auto py-2 font-normal">
                    <Link
                      href={investmentPath(row, chosen)}
                      className="font-medium underline-offset-4 hover:underline"
                    >
                      {row.ticker}
                    </Link>
                    <Secondary>
                      {row.code} · {row.code_name}
                    </Secondary>
                  </TableHead>
                  {(
                    [
                      [row.previous_quantity, row.previous_cost],
                      [row.quantity, row.cost],
                    ] as const
                  ).map(([quantity, cost], index) => (
                    <TableCell key={index} className={numeric}>
                      {isZero(cost) &&
                      (quantity == null || isZero(quantity)) ? (
                        <Dash label="Sem posição" />
                      ) : (
                        <>
                          <Money value={cost} currency={BRL} />
                          {holdingUnits(row, quantity) ? (
                            <Secondary>{holdingUnits(row, quantity)}</Secondary>
                          ) : null}
                        </>
                      )}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <p className="text-sm text-muted-foreground">
            Nenhum bem em 31/12/{year - 1} nem em 31/12/{year}.
          </p>
        )}
        {data.pgbl_plans.length ? (
          <p className="text-sm text-muted-foreground">
            PGBL não entra em Bens e direitos: as contribuições do ano vão em
            Pagamentos efetuados ({data.pgbl_plans.join(", ")}).
          </p>
        ) : null}
        <AssetsMethod data={data} />
      </Part>
      {taxable.length ? (
        <Part
          id="income-tax-taxable"
          title="Rendimentos tributáveis recebidos de pessoa jurídica"
          note="Resgates de previdência na tabela progressiva, com o CNPJ da seguradora como fonte pagadora. O IR retido de 15% é abatido no ajuste anual."
        >
          <ExclusiveTable
            caption={`Resgates de previdência na tabela progressiva em ${year}`}
            rows={taxable}
          />
        </Part>
      ) : null}
      {exempt.length || exemptGains.length ? (
        <Part
          id="income-tax-exempt"
          title="Rendimentos isentos e não tributáveis"
          note="Dividendos no código 09; LCI, LCA, CRI, CRA e debêntures incentivadas no 12; ganhos com ações até R$ 20 mil no 20; rendimentos de FII e Fiagro no 26."
        >
          <IncomeTable
            caption={`Rendimentos isentos de ${year}`}
            rows={exempt}
            extra={exemptGains}
          />
        </Part>
      ) : null}
      {exclusive.length ? (
        <Part
          id="income-tax-jcp"
          title="Rendimentos sujeitos à tributação exclusiva"
          note={`Aplicações financeiras no código 06, pelo valor líquido; JCP no código 10${exclusive.some((row) => row.kind === "pension_exclusive") ? "; resgates de previdência na tabela regressiva no código 12 (Outros), com o CNPJ da seguradora" : ""}.`}
        >
          <ExclusiveTable
            caption={`Rendimentos sujeitos à tributação exclusiva em ${year}`}
            rows={exclusive}
          />
          {unconfirmed ? (
            <p className="text-sm text-muted-foreground">
              ETF de renda fixa: a corretora retém o imposto na venda e ele não
              está nas notas. O valor líquido que vai na declaração é o do
              informe de rendimentos.
            </p>
          ) : null}
        </Part>
      ) : null}
      {foreign.length ? (
        <Part
          id="income-tax-foreign"
          title="Dividendos de BDR"
          note="Não são isentos como os dividendos de empresas brasileiras: entram como rendimento recebido do exterior."
        >
          <IncomeTable
            caption={`Dividendos de BDR de ${year}`}
            rows={foreign}
          />
        </Part>
      ) : null}
      {sheets.length || !isZero(data.withholding_left) ? (
        <Part id="income-tax-variable" title="Renda variável">
          <p className="text-sm text-muted-foreground">
            Uma tabela por ficha da declaração. O detalhe de cada mês está na{" "}
            <Link
              href={taxHref("/taxes", year, chosen)}
              className="underline underline-offset-4"
            >
              apuração mensal
            </Link>
            .
          </p>
          <PoolSheets data={data} sheets={sheets} />
          {!isZero(data.withholding_left) ? (
            <p className="text-sm text-muted-foreground">
              IRRF não compensado no ano:{" "}
              <Money value={data.withholding_left} currency={BRL} />.
            </p>
          ) : null}
        </Part>
      ) : null}
      {data.pension_contributions.length ? (
        <Part
          id="income-tax-payments"
          title="Pagamentos efetuados"
          note="Contribuições ao PGBL no código 36, com o CNPJ da seguradora. Só no modelo completo, e dedutíveis até 12% do rendimento tributável da declaração."
        >
          <Table className="min-w-3xl table-fixed">
            <TableCaption className="sr-only">
              Contribuições ao PGBL em {year}
            </TableCaption>
            <Widths percent={[70, 30]} />
            <TableHeader>
              <TableRow>
                <TableHead scope="col">Plano</TableHead>
                <TableHead scope="col" className="text-right">
                  Valor pago
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.pension_contributions.map((row) => (
                <TableRow key={row.instrument_id}>
                  <TableHead scope="row" className="font-normal">
                    {row.ticker} · PGBL
                  </TableHead>
                  <TableCell className={numeric}>
                    <Money value={row.amount} currency={BRL} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
            {data.pension_contributions.length > 1 ? (
              <TableFooter>
                <TableRow>
                  <TableHead scope="row">Total</TableHead>
                  <TableCell className={numeric}>
                    <Money
                      value={sumDecimals(
                        data.pension_contributions.map((row) => row.amount)
                      )}
                      currency={BRL}
                    />
                  </TableCell>
                </TableRow>
              </TableFooter>
            ) : null}
          </Table>
        </Part>
      ) : null}
    </>
  )
}

function AssetsMethod({ data }: { data: IncomeTax }) {
  return (
    <details className="text-sm">
      <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
        Sobre os bens
      </summary>
      <ul className="mt-3 grid list-disc gap-2 pl-5 text-muted-foreground">
        <li>
          Cada bem aparece pelo custo de aquisição do que estava em carteira em
          31/12, como a Receita pede: ações e outros ativos da bolsa pelo custo
          médio do CPF, os demais pelo valor aplicado nas aplicações ainda em
          carteira. Informes de bancos e administradores às vezes mostram o
          saldo com os rendimentos; confira o critério do informe.
        </li>
        <li>
          O grupo e o código são os da tabela de Bens e direitos do programa
          IRPF {data.year + 1}. ETF de renda fixa, o da lista ETF-RF da B3, vai
          no código 07.08; os demais ETF, no 07.06.
          {data.multimarket_funds.length ? (
            <>
              {" "}
              Multimercados ({data.multimarket_funds.join(", ")}) podem ir no
              07.13 em vez do 07.01: use o código do informe do administrador.
            </>
          ) : null}
        </li>
        <li>
          Aplicações e fundos só precisam ser declarados com saldo acima de R$
          140,00 em 31/12; ações e outros ativos da bolsa, com custo a partir de
          R$ 1.000,00. VGBL entra pelos aportes ainda em carteira, sem os
          rendimentos.
        </li>
        {data.year === new Date().getFullYear() ? (
          <li>
            O ano ainda não acabou: a segunda coluna mostra a posição de hoje.
          </li>
        ) : null}
      </ul>
    </details>
  )
}
