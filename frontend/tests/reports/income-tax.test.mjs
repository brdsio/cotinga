import assert from "node:assert/strict"
import test from "node:test"
import "../support/tsx-loader.mjs"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { plainMoney } from "../support/money-markup.mjs"

const { MonthDetail } =
  await import("../../components/reports/income-tax-month.tsx")
const { AnnualReturn } =
  await import("../../components/reports/income-tax-annual.tsx")
const { taxHref } =
  await import("../../components/reports/income-tax-parts.tsx")
const { monthName, isActive, defaultMonth, salesByTreatment } =
  await import("../../lib/reports/income-tax.ts")

const text = (element) =>
  plainMoney(renderToStaticMarkup(element))
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")

const month = (overrides = {}) => ({
  month: "2025-04-01",
  stock_sales: "24000",
  exempt: false,
  exempt_gain: "0",
  result: "14000",
  loss_after: "0",
  tax: "1800",
  withholding_month: "1.20",
  withholding_used: "1.20",
  previous_darf: "0",
  darf: "1798.80",
  carried: "0",
  due_date: "2025-05-30",
  pools: [
    {
      pool: "common",
      rate: "0.15",
      result: "14000",
      loss_used: "2000",
      taxable: "12000",
      tax: "1800",
      loss_after: "0",
    },
  ],
  sales: [
    {
      trade_date: "2025-04-10",
      instrument_id: 1,
      ticker: "ABCD3",
      category: "stock",
      day_trade: false,
      quantity: "1000",
      sale_value: "24000",
      cost: "10000",
      result: "14000",
    },
  ],
  ...overrides,
})

test("only months with something to show get a row", () => {
  assert.equal(monthName("2025-04-01"), "Abril")
  const quiet = month({
    month: "2025-05-01",
    stock_sales: "0",
    result: "0",
    tax: "0",
    darf: "0",
    sales: [],
    pools: [],
  })
  assert.equal(isActive(quiet), false)
  assert.equal(isActive(month()), true)
  assert.equal(defaultMonth([month(), quiet]), "2025-04-01")
})

test("a month adds its tax up to the DARF and lists the sales at the CPF's cost", () => {
  const html = text(createElement(MonthDetail, { month: month() }))
  for (const part of [
    "Abril de 2025",
    "Vendas de ações tributáveis: R$ 24.000,00, acima do limite de R$ 20.000,00.",
    "Apuração Base de cálculo Alíquota Valor Operações comuns · após compensar R$ 2.000,00 de prejuízo R$ 12.000,00 15% R$ 1.800,00",
    "IRRF a abater — Sem base de cálculo — Sem alíquota R$ 1,20",
    "DARF (código 6015) até 30/05/2025 R$ 1.798,80",
    // The category is not repeated on every sale; only day trade is named.
    "ABCD3 10/04/2025 1.000 ações R$ 24.000,00 R$ 10.000,00",
  ])
    assert.ok(html.includes(part), `${part}\n${html}`)
  assert.doesNotMatch(html, /Ação|Modalidade/)
})

test("an exempt month says why, a loss says it carries, a small DARF waits", () => {
  const html = text(
    createElement(MonthDetail, {
      month: month({
        stock_sales: "15000",
        exempt: true,
        exempt_gain: "5000",
        tax: "4",
        withholding_used: "0",
        darf: "0",
        carried: "4",
        due_date: null,
        pools: [
          {
            pool: "fii",
            rate: "0.2",
            result: "20",
            loss_used: "0",
            taxable: "20",
            tax: "4",
            loss_after: "0",
          },
          {
            pool: "day_trade",
            rate: "0.2",
            result: "-30",
            loss_used: "0",
            taxable: "0",
            tax: "0",
            loss_after: "30",
          },
        ],
      }),
    })
  )
  for (const part of [
    "Vendas de ações isentas: R$ 15.000,00, dentro do limite de R$ 20.000,00.",
    "Prejuízo de R$ 30,00 em day trade, a compensar",
    "FII e Fiagro R$ 20,00 20% R$ 4,00",
    "Fica para o mês seguinte, abaixo de R$ 10,00 R$ 4,00",
  ])
    assert.ok(html.includes(part), `${part}\n${html}`)
})

test("the annual return lists assets, exempt income, JCP and losses", () => {
  const html = text(
    createElement(AnnualReturn, {
      data: {
        year: 2025,
        years: [2025],
        months: [],
        holdings: [
          {
            instrument_id: 1,
            ticker: "ABCD3",
            name: null,
            category: "stock",
            code: "03.01",
            code_name: "Ações",
            asset_class: "equity",
            product: null,
            previous_quantity: "0",
            previous_cost: "0",
            quantity: "1000",
            cost: "10000",
          },
          {
            instrument_id: 3,
            ticker: "CDB XP 11% a.a. 01/2030",
            name: null,
            category: "bank",
            code: "04.02",
            code_name: "Títulos sujeitos à tributação",
            asset_class: "private_credit",
            product: "deposit",
            previous_quantity: null,
            previous_cost: "5000",
            quantity: null,
            cost: "5000",
          },
          {
            instrument_id: 4,
            ticker: "Alfa FIF RF",
            name: null,
            category: "fund",
            code: "07.01",
            code_name: "Fundos com come-cotas",
            asset_class: "fund",
            product: "fund",
            previous_quantity: "0",
            previous_cost: "0",
            quantity: "950.123",
            cost: "1000",
          },
        ],
        incomes: [
          {
            instrument_id: 2,
            ticker: "FUND11",
            category: "fii",
            kind: "income",
            gross: "50",
            withholding: "0",
            net: "50",
          },
          {
            instrument_id: 1,
            ticker: "ABCD3",
            category: "stock",
            kind: "jcp",
            gross: "1000",
            withholding: "150",
            net: "850",
          },
        ],
        exempt_stock_gains: "5000",
        exempt_fund_gains: "0",
        losses: [],
        withholding_left: "0",
        unclassified: [],
        unverified: [],
        bonuses: [],
        listed: true,
        pgbl_plans: ["Beta Prev"],
        multimarket_funds: [],
        pension_contributions: [],
      },
    })
  )
  assert.match(html, /Bem 31\/12\/2024 31\/12\/2025/)
  // No losses or IRRF left: no "Renda variável" block with zeros.
  assert.doesNotMatch(html, /Renda variável/)
  assert.match(
    html,
    /ABCD3 03\.01 · Ações — Sem posição R\$ 10\.000,00 1\.000 ações/
  )
  // Bank titles have no units; funds count quotas with 2 decimals.
  assert.match(
    html,
    /CDB XP 11% a\.a\. 01\/2030 04\.02 · Títulos sujeitos à tributação R\$ 5\.000,00 R\$ 5\.000,00 Alfa/
  )
  assert.match(
    html,
    /07\.01 · Fundos com come-cotas — Sem posição R\$ 1\.000,00 950,12 cotas/
  )
  // A PGBL is not a bem: where its contributions go.
  assert.match(html, /Pagamentos efetuados \(Beta Prev\)/)
  // One kind of income: no type column repeating it.
  assert.match(html, /Ativo Valor FUND11 R\$ 50,00/)
  assert.match(
    html,
    /Ganhos em vendas de ações até R\$ 20 mil no mês R\$ 5\.000,00 Total R\$ 5\.050,00/
  )
  assert.match(html, /ABCD3 R\$ 1\.000,00 R\$ 150,00 R\$ 850,00/)
  assert.doesNotMatch(html, /Dividendos de BDR/)
})

test("an exempt stock sale and a BDR sale in the same month are told apart", () => {
  const sale = (ticker, category, value, day_trade = false) => ({
    trade_date: "2025-02-10",
    instrument_id: 1,
    ticker,
    category,
    day_trade,
    quantity: "1",
    sale_value: value,
    cost: "0",
    result: value,
  })
  const exempt = month({
    exempt: true,
    sales: [
      sale("ABCD3", "stock", "15000"),
      sale("ABCD3", "stock", "500", true),
      sale("AAPL34", "bdr", "8000"),
    ],
  })
  // BDR and day trade always pay; only swing ações within the limit are exempt.
  assert.deepEqual(salesByTreatment(exempt), {
    exempt: "15000",
    taxable: "8500",
  })
  assert.deepEqual(salesByTreatment({ ...exempt, exempt: false }), {
    exempt: "0",
    taxable: "23500",
  })
})

test("the return's variable income has one table per sheet, month by month", () => {
  const pool = (overrides) => ({
    rate: "0.15",
    result: "0",
    loss_before: "0",
    loss_used: "0",
    taxable: "0",
    tax: "0",
    loss_after: "0",
    withholding: "0",
    ...overrides,
  })
  const html = text(
    createElement(AnnualReturn, {
      data: {
        year: 2025,
        years: [2025],
        months: [
          month({
            month: "2025-01-01",
            pools: [
              pool({ pool: "common", loss_before: "500", loss_after: "500" }),
              pool({
                pool: "fii",
                rate: "0.2",
                loss_before: "80",
                loss_after: "80",
              }),
            ],
          }),
          month({
            pools: [
              pool({
                pool: "common",
                result: "14000",
                loss_before: "500",
                loss_used: "500",
                taxable: "13500",
                tax: "2025",
                withholding: "1.20",
              }),
              pool({
                pool: "fii",
                rate: "0.2",
                loss_before: "80",
                loss_after: "80",
              }),
            ],
          }),
        ],
        holdings: [],
        incomes: [],
        exempt_stock_gains: "0",
        exempt_fund_gains: "0",
        losses: [],
        withholding_left: "0.39",
        unclassified: [],
        unverified: [],
        bonuses: [],
        listed: true,
        pgbl_plans: ["Beta Prev"],
        multimarket_funds: [],
        pension_contributions: [],
      },
    })
  )
  for (const part of [
    // Every month, as the return asks: January carries last year's loss.
    "Janeiro — Sem resultado R$ 500,00 — Sem base de cálculo R$ 500,00 — Sem imposto — Sem IRRF Abril +R$ 14.000,00 R$ 500,00 R$ 13.500,00 — Sem prejuízo R$ 2.025,00 R$ 1,20 Total de 2025 +R$ 14.000,00 Sem total R$ 2.025,00 R$ 1,20",
    // A sheet with only an old loss is still a table, with its values.
    "FII e Fiagro · fundos imobiliários e do agronegócio FII e Fiagro em 2025, mês a mês Mês Resultado Prejuízo anterior Base de cálculo Prejuízo a compensar Imposto devido IRRF Janeiro — Sem resultado R$ 80,00",
    "IRRF não compensado no ano: R$ 0,39.",
  ])
    assert.ok(html.includes(part), `${part}\n${html}`)
  assert.doesNotMatch(html, /Day trade/)
})

test("fixed income goes to code 12 when exempt and to code 06 by the net", () => {
  const income = (instrument_id, ticker, kind, gross, withholding, net) => ({
    instrument_id,
    ticker,
    category: "bank",
    kind,
    gross,
    withholding,
    net,
  })
  const html = text(
    createElement(AnnualReturn, {
      data: {
        year: 2025,
        years: [2025],
        months: [],
        holdings: [],
        incomes: [
          income(1, "LCA XP", "exempt_fixed_income", "300", "0", "300"),
          income(2, "CDB XP", "fixed_income", "50", "10", "40"),
          income(3, "IMAB11", "fixed_income", "400", null, "400"),
          income(4, "ABCD3", "jcp", "100", "15", "85"),
          income(
            5,
            "Beta Prev · PGBL",
            "pension_taxable",
            "1200",
            "180",
            "1020"
          ),
        ],
        exempt_stock_gains: "0",
        exempt_fund_gains: "0",
        losses: [],
        withholding_left: "0",
        unclassified: [],
        unverified: [],
        bonuses: [],
        listed: true,
        pgbl_plans: [],
        multimarket_funds: [],
        pension_contributions: [
          { instrument_id: 5, ticker: "Beta Prev", amount: "6000" },
        ],
      },
    })
  )
  assert.match(html, /LCA XP R\$ 300,00/)
  // Applications and JCP side by side: a type column tells them apart.
  assert.match(
    html,
    /CDB XP Aplicações financeiras R\$ 50,00 R\$ 10,00 R\$ 40,00/
  )
  assert.match(html, /IMAB11 Aplicações financeiras R\$ 400,00 Não confirmado/)
  assert.match(html, /ABCD3 JCP R\$ 100,00 R\$ 15,00 R\$ 85,00/)
  assert.match(html, /a corretora retém o imposto na venda/)
  // Progressive table: a taxable income; PGBL contributions: code 36.
  assert.match(
    html,
    /Rendimentos tributáveis recebidos de pessoa jurídica .* Beta Prev · PGBL R\$ 1\.200,00 R\$ 180,00 R\$ 1\.020,00/
  )
  assert.match(
    html,
    /Pagamentos efetuados .*código 36.* Beta Prev · PGBL R\$ 6\.000,00/
  )
})

test("a tax link carries the portfolio only once it was chosen", () => {
  assert.equal(taxHref("/taxes", 2025, undefined), "/taxes?year=2025")
  assert.equal(
    taxHref("/taxes", 2025, 2, "03"),
    "/taxes?year=2025&portfolio_id=2&month=03"
  )
})
