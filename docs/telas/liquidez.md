# Liquidez

A tela `/liquidity` responde quando cada investimento vira dinheiro, se a venda
ou o resgate for pedido hoje. A data é a do dinheiro disponível, não a da venda.

O item aparece no menu depois da primeira operação. Sem portfólio escolhido, a
tela soma todos; `?portfolio_id=` mostra um só.

## O que a tela mostra

- A frase do topo: a parte da carteira que vira dinheiro em até 5 dias úteis.
- Um aviso, se algum fundo não tem prazo de resgate: quantos, quanto somam e
  "Informar prazo", que abre o diálogo.
- Uma barra com as faixas em ordem de prazo e marcas do acumulado até D+1, até
  30 dias e até 1 ano. Marcas próximas demais cedem lugar à de prazo mais longo.
- Uma tabela por faixa, com valor, parte do total e acumulado. Cada faixa abre
  nos seus investimentos, com a regra e a data. O que não tem data não entra no
  acumulado: no lugar dele há um travessão.

## Regra de cada classe

| Investimento | Quando o dinheiro chega |
| --- | --- |
| Bolsa | D+2, em pregões da B3 |
| Tesouro Direto | D+1, em pregões da B3 |
| Educa+ e Renda+ com menos de 60 dias | D+1 depois da carência |
| Fundos e previdência | Prazo de pagamento do resgate |
| Fundo fechado | Na data prevista de encerramento, se informada |
| Título bancário com liquidez diária | No mesmo dia útil |
| Título bancário sem liquidez diária | No vencimento |
| Debêntures, CRI e CRA | No vencimento |

Um pedido num fim de semana ou feriado conta a partir do dia útil seguinte. Um
vencimento em dia não útil passa para o próximo. Fora da bolsa e do Tesouro, os
dias úteis são os do calendário bancário nacional, que difere do da B3: na
véspera de Natal, por exemplo, não há pregão.

### Tesouro Direto

Uma venda pedida até as 13h é paga no mesmo dia; depois disso, no dia útil
seguinte. O cálculo usa sempre D+1.

Educa+ e Renda+ não podem ser vendidos nos 60 dias depois de cada compra. A
regra vale por lote. O título aparece em linhas separadas: uma com o que está
livre e uma para cada data de fim de carência. O valor é dividido na proporção
das unidades.

### Fundos e previdência

O prazo usado é o de pagamento, contado do pedido, em dias úteis ou corridos. O
prazo de cotização é guardado, mas não muda a data. Em dias corridos, um
pagamento em dia não útil passa para o próximo.

Vale primeiro o prazo que o investidor informou. Sem ele, o do cadastro da CVM.
Sem nenhum, o fundo fica em "Prazo não informado" e o diálogo pede os dados:

- cotização e pagamento, em dias, de 0 a 3650;
- contagem em dias úteis ou corridos;
- o pagamento não pode vir antes da cotização.

Um fundo fechado, como muitos FIPs, não tem resgate: o dinheiro volta no
encerramento. Marcado assim no diálogo, conta a data prevista de encerramento,
que é opcional. Sem ela, ou depois que ela passa, o valor fica em "Sem resgate"
e o aviso não aparece.

O prazo informado é gravado para aquele usuário e fundo. "Alterar prazo", na
linha do fundo dentro da faixa, o corrige. Apagá-lo
(`DELETE /api/funds/{id}/redemption-terms`) restabelece o da CVM.

## Faixas

| Faixa | Limite |
| --- | --- |
| Até D+1 | 1 dia útil |
| De D+2 a D+5 | 5 dias úteis |
| De D+6 a 30 dias | 30 dias corridos |
| De 31 a 90 dias | 90 dias corridos |
| De 91 a 180 dias | 180 dias corridos |
| De 181 dias a 1 ano | mesmo dia do ano seguinte |
| De 1 a 5 anos | mesmo dia, cinco anos depois |
| Mais de 5 anos | sem limite |
| Sem resgate | fundo fechado, sem data de encerramento |
| Prazo não informado | sem data conhecida |

As duas primeiras contam dias úteis nacionais, inclusive para a bolsa. O dia
29/02 vira 28/02 fora de ano bissexto.

## Valores

São brutos, com a mesma regra da [alocação](alocacao.md#valores). O IR do
resgate ou do DARF não é descontado. Venda a descoberto não entra: é uma dívida,
não dinheiro a receber.

## Limites

- Não considera vender um título antes do vencimento no mercado secundário, nem
  a perda de preço que isso traria.
- Carência de título bancário não é considerada.
- As amortizações de um fundo fechado antes do encerramento não são previstas.
- Cupons, juros e amortizações antes do vencimento não viram linhas: o título
  inteiro fica na data do vencimento.
- Não mede volume negociado. Toda posição da bolsa conta como vendável hoje.
- Um título bancário em liquidação do emissor segue a regra comum, sem previsão
  do pagamento da garantia. Veja [garantias](garantias.md).

## No código

- `backend/app/reports/liquidity.py`: regras, faixas e datas.
- `backend/app/market/calendar.py`: os calendários da B3 e nacional.
- `backend/app/funds/services.py`: o prazo em vigor (`redemption_terms_of`).
- `backend/app/routers/reports.py`: `GET /api/liquidity`.
- `frontend/components/reports/liquidity-view.tsx`: a tela.
- `frontend/components/reports/redemption-terms-dialog.tsx`: o diálogo do prazo.
- `frontend/lib/reports/liquidity-bar.ts`: segmentos e marcas da barra.
- Testes: `backend/tests/reports/test_liquidity.py`,
  `frontend/tests/reports/liquidity-bar.test.mjs` e
  `frontend/tests/reports/liquidity-view.test.mjs`.

Os itens vêm ordenados pela data em que o dinheiro chega; os sem data ficam no
fim. O campo `rule` diz qual regra gerou a data: `settlement`, `daily`,
`maturity`, `lockup`, `closed`, `missing_terms` ou `unknown`.
