# Tesouro Direto

Esta classe cobre os títulos públicos vendidos no Tesouro Direto. O investidor
registra compras e vendas. Cupons, parcelas mensais, vencimento e taxa de
custódia entram sozinhos, calculados a partir dos dados do Tesouro.

De onde vêm o catálogo, os preços e os pagamentos:
[dados de mercado](../dados-de-mercado.md).

## Títulos

Um título é um tipo e um vencimento. O código junta a sigla do Tesouro e a
data: `NTNB-20350515`.

| Título | Sigla | Antes do vencimento |
| --- | --- | --- |
| Tesouro Selic | LFT | nada |
| Tesouro Prefixado | LTN | nada |
| Tesouro Prefixado com Juros Semestrais | NTNF | cupom semestral |
| Tesouro IPCA+ | NTNBP | nada |
| Tesouro IPCA+ com Juros Semestrais | NTNB | cupom semestral |
| Tesouro IGPM+ com Juros Semestrais | NTNC | cupom semestral |
| Tesouro Educa+ | EDUCA | 60 parcelas mensais |
| Tesouro Renda+ Aposentadoria Extra | RENDA | 240 parcelas mensais |

O nome leva o ano do vencimento. Educa+ e Renda+ levam o ano em que a renda
começa: o Educa+ 2026 vence em 2030. Se dois títulos do mesmo tipo vencem no
mesmo ano, o nome traz a data completa.

A busca aceita nome, ano, vencimento ou código de mercado ("ipca 2035",
"ntn-b"). Os títulos ainda ofertados vêm primeiro. Na venda aberta pelo menu,
a lista traz só os títulos em carteira.

## O que se registra

| Campo | Compra | Venda | Cupom informado |
| --- | --- | --- | --- |
| Título, portfólio e plataforma | sim | sim | vêm do aviso |
| Data | sim | sim | vem do aviso |
| Preço unitário | sim | sim | valor por título |
| Quantidade | sim | sim, ou tudo | vem do aviso |
| IR retido | não | sim | sim |
| IOF e taxa de custódia | não | sim | não |
| Custos | sim | não | não |

A API aceita o valor em reais no lugar da quantidade e o arredonda para
centésimos de título, a fração que o Tesouro vende. Os custos da compra entram
no valor investido.

### Validações

- A data não pode ser futura. Compra e venda têm de ser antes do vencimento.
- A compra não pode ser mais de dez dias anterior ao primeiro preço do título.
- A plataforma tem de ser em reais.
- A venda não pode passar dos títulos que havia no dia, naquele portfólio e
  plataforma.
- O cupom só vale para títulos com juros semestrais, até sete dias depois do
  vencimento.
- Editar ou excluir refaz a conta. Excluir uma compra que sustenta uma venda
  posterior é recusado.

Repetir o mesmo envio não duplica a operação. Uma edição sobre uma versão
antiga é recusada.

## Posição

Cada compra é um lote, com data e preço próprios. A venda consome os lotes
mais antigos primeiro (PEPS), no mesmo portfólio e plataforma.

### Marcação

A posição vale pelo **preço de venda** do Tesouro, o que ele paga a quem vende
antes do vencimento. O preço de compra é outro e só serve de sugestão no
formulário.

O Tesouro publica os preços com cerca de três dias úteis de atraso. Depois de
uma compra recente, a página avisa que o gráfico espera o primeiro preço
posterior a ela.

### Resultado

O resultado é antes do IR e da taxa de custódia, e inclui cupons e parcelas.
Encerrada a posição, sai dele o que foi retido: IR, IOF e custódia. O
percentual é ponderado no tempo: veja [evolução](../telas/evolucao.md).

## Cupons e parcelas

O pagamento vai para os títulos comprados **antes do pregão anterior** ao dia
dele. Nesse pregão o preço de compra já vem sem o cupom, então quem compra ali
não o recebe. Um pagamento que cai em dia sem pregão é feito no seguinte.

### De onde vem o valor do cupom

1. O arquivo do Tesouro, quando traz o pagamento.
2. No Prefixado com juros, o valor fixo de R$ 48,808850 por título.
3. O valor que o investidor informou.
4. Sem nenhum dos três, o cupom fica em falta.

O arquivo só é completo a partir de meados de 2012. Para um cupom em falta, a
página de detalhes mostra um aviso com "Informar cupom", que pede o valor por
título e o IR retido. A quantidade vem da carteira naquele dia. Um pagamento
recente não é dado como em falta enquanto os preços publicados não passarem
dele em três dias.

Uma parcela sem valor também gera aviso, mas não há como informá-la.

### Parcelas de Educa+ e Renda+

Cada parcela devolve parte do custo, na proporção entre ela e o preço do
título no pregão anterior. Só o restante é rendimento.

## Vencimento

No vencimento, todos os títulos em carteira são resgatados pelo valor que o
Tesouro publica. A posição encerra sozinha e não aceita operação depois disso.

Enquanto o valor não sai, o Cotinga estima: R$ 1.000 no Prefixado, com ou sem
juros, e o último preço de venda nos demais. A página de detalhes avisa que é
uma estimativa, e o valor oficial a substitui quando chega.

## Taxa de custódia da B3

### Regra geral

A taxa se acumula por dia corrido, sobre o valor dos títulos pelo preço de
venda, e é dividida por 365.

| Período | Taxa ao ano |
| --- | --- |
| até 2018 | 0,30% |
| 2019 a 2021 | 0,25% |
| desde 2022 | 0,20% |

Cobrança:

- até julho de 2024, no primeiro dia útil de janeiro e de julho. Um total de
  até R$ 10 fica para a cobrança seguinte;
- na venda e no vencimento, o que estiver acumulado;
- desde 31/12/2024, também no cupom, e não mais em janeiro e julho.

### Tesouro Selic

Desde agosto de 2020, é isento até R$ 10.000 por investidor. O Cotinga soma
todos os títulos Selic do portfólio, que equivale a um CPF, em qualquer
plataforma. A taxa incide só sobre o que passa do limite.

### Educa+ e Renda+

Levados ao vencimento, não pagam a taxa sobre o resgate. Pagam em dois casos:

| Caso | Educa+ | Renda+ |
| --- | --- | --- |
| Venda antecipada, 0,50% ao ano | menos de 7 anos | menos de 10 anos |
| Venda antecipada, 0,20% ao ano | de 7 a menos de 14 | de 10 a menos de 20 |
| Venda antecipada, 0,10% ao ano | 14 anos ou mais | 20 anos ou mais |
| Parcela mensal, 0,10% ao ano sobre o excesso | acima de 4 salários mínimos | acima de 6 salários mínimos |

A taxa da venda incide sobre o valor vendido e o tempo desde a compra. Os
salários mínimos ficam numa tabela fixa em `backend/app/government_bonds/ledger.py`.
Um ano que não está nela usa o último valor conhecido.

## Imposto de renda e IOF

| Prazo desde a compra | IR |
| --- | --- |
| até 180 dias | 22,5% |
| de 181 a 360 dias | 20% |
| de 361 a 720 dias | 17,5% |
| acima de 720 dias | 15% |

O prazo é o de cada lote. A base depende do evento:

| Evento | Base do IR |
| --- | --- |
| Venda | ganho, menos IOF e taxa de custódia |
| Vencimento | ganho, menos taxa de custódia |
| Cupom | valor do cupom, menos a custódia cobrada com ele |
| Parcela | parte que é rendimento, menos a custódia cobrada com ela |

O IOF incide só sobre o ganho de vendas nos primeiros 29 dias, de 96% no
primeiro dia a 3% no 29º. A base e o imposto de um lote nunca ficam negativos.

### Informado e calculado

| Onde | Valor usado |
| --- | --- |
| Posição aberta: IR, IOF, custódia e valor líquido | estimativa de vender tudo pelo último preço |
| Venda registrada | o que foi salvo; campo em branco é zero |
| Cupom informado | o IR salvo; em branco, a estimativa |
| Demais cupons, parcelas e vencimento | sempre a estimativa |

O formulário de venda preenche IR, IOF e custódia com a estimativa e os
atualiza até o investidor digitar um valor. O extrato pode arredondar de outro
jeito. Na declaração anual, veja
[imposto de renda](../telas/imposto-de-renda.md). Prazo para virar dinheiro:
[liquidez](../telas/liquidez.md).

## Formulário

- A data abre no último dia de semana e só aceita pregões da B3.
- O preço sugerido é o de compra ou o de venda do Tesouro, conforme a
  operação. Sem preço no dia, vale o último da semana anterior; sem nenhum, o
  formulário pede o do extrato. Um preço digitado fica até mudar o título, a
  data ou o tipo de operação.
- Na venda, a tela mostra os títulos disponíveis e oferece "Vender tudo". Só
  aparecem os lugares que têm o título.
- A edição abre com o preço e os custos salvos; na venda, também com o IR, o
  IOF e a custódia.

## Página de detalhes

Fica em `/investments/[id]`, como em todas as classes. Mostra:

1. os cupons e parcelas sem valor, com a ação de informar o cupom;
2. valor bruto, valor investido, resultado e valor líquido. Encerrada a
   posição, total resgatado, valor investido, resultado e o que foi retido;
3. o gráfico dos preços e da posição;
4. as compras em carteira, cada uma com ganho, cupons ou parcelas recebidos,
   alíquota e faixa, custódia e valor líquido;
5. o histórico, com operações, pagamentos e cobranças de custódia. Só compras,
   vendas e cupons informados podem ser editados ou excluídos;
6. "Sobre o cálculo", com as regras e os avisos.

Depois do vencimento, o botão "Registrar operação" fica desativado.

## Onde está no código

| Assunto | Arquivo |
| --- | --- |
| Lotes, pagamentos, custódia e impostos | `backend/app/government_bonds/ledger.py` |
| Operações, posição e isenção do Selic | `backend/app/government_bonds/services.py` |
| Página de detalhes | `backend/app/government_bonds/details.py` |
| Atualização dos preços e pagamentos | `backend/app/government_bonds/sync.py` |
| Catálogo, nomes e datas de pagamento | `backend/app/sources/tesouro_direto.py` |
| Tabelas de IR e IOF | `backend/app/core/taxation.py` |
| Gravação, edição e versões, comuns às classes | `backend/app/core/asset_movements.py` |
| Rotas e contratos da API | `backend/app/routers/government_bonds.py`, `backend/app/schemas/government_bonds.py` |
| Telas | `frontend/components/government-bonds`, `frontend/lib/government-bonds/format.ts` |
| Testes | `backend/tests/government_bonds/test_government_bonds.py` |
