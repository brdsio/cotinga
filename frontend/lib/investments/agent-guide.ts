import { registerLinkHref } from "@/lib/investments/register-link"

/**
 * What an agent in the browser needs to record and check operations, as
 * plain text at /llms.txt. No screen shows it: the investor uses the forms
 * as always, and this is only how an agent reaches them directly.
 */

const EXAMPLES: [string, string, string][] = [
  [
    "Bolsa (ações, FIIs, ETFs, BDRs)",
    "asset é o ticker; também quantity, price e fees.",
    registerLinkHref({
      segment: "listed",
      operation: "buy",
      asset: "PETR4",
      date: "2026-12-01",
      quantity: "100",
      price: "38.50",
      fees: "4.90",
      account: "XP",
    }),
  ],
  [
    "Fundos de investimento",
    "asset é o CNPJ ou o nome do fundo; também amount e price (a cota).",
    registerLinkHref({
      segment: "funds",
      operation: "buy",
      asset: "12.345.678/0001-90",
      date: "2026-12-01",
      amount: "1000",
    }),
  ],
  [
    "Previdência (PGBL e VGBL)",
    "asset é o CNPJ ou o nome do fundo do plano; também amount, plan (PGBL ou VGBL) e regime (regressive ou progressive).",
    registerLinkHref({
      segment: "funds",
      product: "pension",
      operation: "buy",
      asset: "12.345.678/0001-90",
      date: "2026-12-01",
      amount: "500",
      plan: "VGBL",
      regime: "regressive",
    }),
  ],
  [
    "Tesouro Direto",
    "asset é o nome do título, como o Tesouro o escreve; também quantity, price e fees (os custos, numa compra; a custódia, numa venda).",
    registerLinkHref({
      segment: "government-bonds",
      operation: "buy",
      asset: "Tesouro Selic 2031",
      date: "2026-12-01",
      quantity: "0.5",
    }),
  ],
  [
    "CDB, LCI, LCA e outras emissões bancárias",
    "Na aplicação, asset é o CNPJ ou o nome do banco, com product (CDB, RDB, LCI, LCA, LCD, LC), indexer (prefixado, cdi, cdi_spread, ipca), rate, maturity e daily=true para liquidez diária; no resgate (operation=sell), asset é o nome do título. Também amount.",
    registerLinkHref({
      segment: "bank-securities",
      bankProduct: "CDB",
      operation: "buy",
      asset: "60.701.190/0001-04",
      date: "2026-12-01",
      amount: "5000",
      indexer: "cdi",
      rate: "102",
      maturity: "2028-12-01",
    }),
  ],
  [
    "Debêntures",
    "asset é o código da debênture; também quantity, price e fees.",
    registerLinkHref({
      segment: "corporate-debt",
      kind: "debenture",
      operation: "buy",
      asset: "PETR16",
      date: "2026-12-01",
      quantity: "10",
    }),
  ],
  [
    "CRI e CRA",
    "asset é o código CETIP; também quantity, price e fees. Um pagamento do extrato é operation=payment, com payment=interest ou payment=amortization.",
    registerLinkHref({
      segment: "corporate-debt",
      kind: "securitized",
      operation: "payment",
      asset: "CRA019003V2",
      date: "2026-12-01",
      payment: "interest",
      quantity: "10",
      price: "12.34",
    }),
  ],
]

export function agentGuide(): string {
  return `# Cotinga

> Acompanhamento de investimentos pessoais. Instruções para um agente que
> registra ou confere operações no navegador, com a sessão de quem usa.

## Conferir antes de registrar

Abra numa aba, com a sessão já aberta:

- /api/movements?start=2026-12-01&end=2026-12-31 — as operações gravadas
  no período, de todas as classes, da mais recente para a mais antiga
  (JSON). Confira ali antes de registrar, para não gravar a mesma operação
  duas vezes. portfolio_id restringe a um portfólio.
- /api/portfolio — os portfólios e as plataformas (corretoras e bancos)
  com os nomes que o usuário cadastrou.

## Registrar uma operação

Abra /investments com register e os campos: o formulário da operação abre
preenchido. Abrir não grava nada: confira os campos e clique no botão do
formulário ("Registrar compra", "Registrar aplicação"...). Uma operação por
endereço.

- Gravou: o diálogo fecha e a região role="status" diz "Operação
  registrada.".
- Não gravou: o diálogo continua aberto. Cada campo com problema fica com
  aria-invalid="true" e diz o motivo logo abaixo (aria-describedby), todos
  de uma vez, e o foco vai ao primeiro. O que não é de um campo só aparece
  num role="alert".
- O ativo (asset) é escolhido pela busca do campo: o código ou o CNPJ
  primeiro, depois o nome. Sem resultado ou com mais de um, o campo fica
  vazio e diz o motivo; escolha pela busca do próprio campo.

Parâmetros comuns:

- register: listed, funds (product=pension para previdência),
  government-bonds, bank-securities ou corporate-debt (kind=securitized
  para CRI e CRA).
- operation: buy (compra, aplicação) ou sell (venda, resgate).
- date: 2026-12-03 ou 03/12/2026.
- portfolio e account: o número ou o nome. Sem eles, o portfólio e a
  plataforma de sempre; com mais de uma plataforma, informe account.
- Números com ponto ou vírgula: 38.50, 38,50 e 1.234,56.

${EXAMPLES.map(
  ([name, fields, href]) => `### ${name}

${fields}

${href}
`
).join("\n")}
## Conferir, editar ou excluir

- A lista de /investments leva à página de cada investimento
  (/investments/{número}); a linha traz data-instrument-id.
- No histórico da página, cada operação traz data-movement-id, o mesmo id
  de /api/movements, e um menu com nome próprio, como "Ações da compra de
  100 PETR4 em 10/12/2026 na plataforma XP".
- Excluir pede confirmação num diálogo. Edite ou exclua só o que o usuário
  pediu. A região role="status" diz o resultado.
- Os gráficos têm "Ver dados" logo abaixo: os mesmos valores em tabela.
- A aba aberta fica no endereço: ?view=financial na página de um
  investimento, ?view=portfolio em /evolution, ?view=security e
  ?view=preferences em /settings.
- Com os valores ocultos, as telas não mostram quantias. Não os revele sem
  o usuário pedir.

## Notas de corretagem

As operações da bolsa também entram pelos PDFs das notas, em
/investments/import: a importação mostra o que vai entrar antes de gravar
e pula as notas já importadas.
`
}
