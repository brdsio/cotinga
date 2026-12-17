# Primeiros passos

## 1. Crie a conta

Na primeira vez, o Cotinga pede nome, e-mail e senha (8 caracteres ou mais).
A conta existe só no banco da sua máquina: não há recuperação de senha por
e-mail. Depois da primeira, o cadastro se fecha; para permitir outras
contas, veja `COTINGA_OPEN_REGISTRATION` em [Operação](operacao.md#variáveis).

A conta nasce com o portfólio "Pessoal" e uma plataforma para cada um dos 33
bancos e corretoras do catálogo.

## 2. Ajuste portfólios e plataformas

- Um **portfólio** é um contribuinte: use um por CPF. O imposto de renda e a
  cobertura do FGC são calculados por portfólio.
- Uma **plataforma** é a sua conta num banco ou corretora. As do
  catálogo já vêm criadas; o que não estiver nele você cadastra com nome e,
  se quiser, o CNPJ impresso na nota de corretagem, que faz a importação
  reconhecê-la.

As telas estão em [Conta e navegação](telas/conta-e-navegacao.md).

## 3. Registre as operações

Registre tudo desde a primeira compra, na ordem que quiser: cada operação
recalcula a posição inteira. Uma venda maior que o saldo daquele dia é
recusada, então as compras entram antes das vendas.

- **Ações, FIIs e ETFs**: digite ou envie o PDF da nota de corretagem.
- **Fundos**: a data é a da cotização, não a do pedido. Informe o IR e o IOF
  do extrato quando tiver.
- **Demais classes**: cada uma tem suas regras, na página dela em
  [`docs/classes`](classes/bolsa.md).

Com muitas operações num extrato, um assistente pode preparar os registros
para você confirmar: veja [Servidor MCP](mcp.md).

## 4. Espere os dados

Ao abrir, o app baixa os arquivos que faltam e mostra o andamento em
Investimentos. A primeira vez demora mais. Daí em diante há uma rodada por
dia, depois do fechamento da bolsa, enquanto o app estiver aberto; veja
[Dados de mercado](dados-de-mercado.md).

## 5. Confira

Compare a posição e o valor bruto de um resgate com o extrato. Diferença em
fundo costuma ser data de cotização errada; em renda fixa, a taxa ou o
indexador. As telas dizem quando falta um dado para o cálculo.

O Cotinga calcula e organiza; não recomenda investimentos nem envia
declaração ou DARF.
