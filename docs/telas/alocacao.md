# Alocação

A tela `/allocation` mostra onde o dinheiro está: renda variável, renda fixa e
alternativos. O critério é o que o investimento é para o investidor, não a forma
jurídica: um ETF de renda fixa conta como renda fixa, e um fundo de ações, como
renda variável.

O item aparece no menu depois da primeira operação. Sem portfólio escolhido, a
tela soma todos; `?portfolio_id=` mostra um só.

## O que a tela mostra

- A frase do topo: o maior grupo e a parte dele na carteira.
- Uma barra com um bloco por grupo, dividido em classes. Partes abaixo de 5%
  ficam sem rótulo; o nome está na dica e na tabela.
- Uma tabela que abre de grupo para classe e de classe para investimento, com o
  valor bruto e a parte do total. Cada classe mostra também a sua parte no
  grupo.

Grupos e classes sem valor não aparecem na tela.

## Grupos e classes

| Grupo | Classes |
| --- | --- |
| Renda variável | Ações, FII, ETF, BDR, Fundos de ações, Outros na bolsa |
| Renda fixa | Pós-fixado, Prefixado, Inflação |
| Alternativos | Multimercados, Cambial |

A renda variável se divide pelo tipo de ativo. A renda fixa, pelo indexador.

## CDBs do mesmo emissor

Um CDB individual aparece como “CDB Alfa · 12/2029”, com o mês e o ano
do vencimento. O nome continua abrindo os detalhes do investimento.

Dentro de cada classe, a tabela soma os CDBs do mesmo emissor (CNPJ) e
indexador. “% do CDI” e “CDI + taxa” ficam em linhas separadas. Na primeira
linha aparecem o emissor e o vencimento comum ou, quando as datas diferem,
“CDB Alfa · Múltiplos Vencimentos”. A segunda linha mostra “CDB” tanto para
um título individual quanto para um grupo. A edição da classe aplica-se
a todos os títulos da linha. A opção automática volta a classificar cada um
pelo próprio indexador.

## Alterar a classe

Abra a classe e clique no lápis ao lado do investimento. Escolha uma classe
de qualquer grupo e clique em **Salvar**. A tabela abre a classe de destino
e indica “classe manual”. A escolha vale para o ativo em todos os portfólios
do usuário, inclusive no relatório de alocação do MCP. O cadastro, as operações,
os impostos e o valor da carteira permanecem iguais.

Para voltar a seguir o cadastro e suas atualizações, selecione **Automática**
e salve. A opção mostra a classe que as regras abaixo indicam.

## Como cada investimento é classificado

### Bolsa

| Tipo | Classe |
| --- | --- |
| Ação | Ações |
| FII | FII |
| ETF | ETF |
| BDR e BDR de ETF | BDR |
| Fiagro, FI-Infra, FIP-IE | Outros na bolsa |
| Sem tipo conhecido | Outros na bolsa |

Um ETF da lista "ETF-RF" da B3 vai para a renda fixa, pelo índice que o nome
cita.

### Renda fixa direta

| Investimento | De onde vem o indexador |
| --- | --- |
| Tesouro Direto | Família do título |
| Títulos bancários | Cadastro do título |
| Debêntures | Índice informado pelo SND |
| CRI e CRA | Taxa digitada; sem ela, a da CVM |

Selic, CDI e CDI mais taxa são pós-fixados. IPCA e IGP-M são inflação.

### Fundos e previdência

Seguem a classe da CVM ou a da ANBIMA, nesta ordem:

1. Ações em qualquer das duas: Fundos de ações.
2. Multimercado; na ANBIMA, também balanceado e data-alvo: Multimercados.
3. Cambial: Cambial.
4. Sem classe nenhuma, mas com "ações" ou "FIA" no nome: Fundos de ações.
5. O restante é renda fixa, pelo nome.

A classe registrada vale mais que o nome: um multimercado com "ações" no nome
continua multimercado.

### Indexador pelo nome

Vale para fundos de renda fixa, previdência e ETF de renda fixa. A primeira
regra que casa decide:

| O nome cita | Classe |
| --- | --- |
| IMA-B, IPCA, IGP-M, NTN-B, DAP, B5, inflação, juro real, índice de preços | Inflação |
| IDkA, sem "pré" | Inflação |
| Pré, prefixado, IRF-M, NTN-F, LTN, IDkA Pré | Prefixado |
| Selic, LFT, DI, CDI, pós-fixado, IMA-S | Pós-fixado |

### Quando o indexador é presumido

Sem nada no nome, o fundo é pós-fixado. A exceção são os "Indexados" da ANBIMA,
contados como inflação, porque a maioria segue o IMA-B. Um título bancário ou
de crédito privado com indexador desconhecido também é contado como pós-fixado.

Nesses casos a tabela escreve "indexador presumido" ao lado do investimento. A
resposta da API traz `presumed: true`.

## Valores

- São brutos, sem descontar o IR do resgate ou do DARF.
- A bolsa usa a cotação do momento, se houver; senão, o último fechamento.
- As demais classes usam o valor de mercado da posição.
- Venda a descoberto e posição sem valor não entram: uma venda a descoberto é
  uma dívida, não uma alocação.

A [liquidez](liquidez.md) usa a mesma regra de valor (`value_of`).

## Limites

- Um fundo conta inteiro numa classe. A tela não abre a carteira do fundo.
- Não há alocação-alvo nem sugestão de rebalanceamento.

## No código

- `backend/app/reports/allocation.py`: regras, expressões dos nomes e somas.
- `backend/app/market/listed_funds.py`: a lista ETF-RF da B3.
- `backend/app/routers/reports.py`: `GET /api/allocation` e `PUT /api/allocation/{instrument_id}`.
- `backend/app/schemas/reports.py`: os grupos, as classes e a resposta.
- `frontend/components/reports/allocation-view.tsx`: a tela e seus rótulos.
- `frontend/lib/reports/allocation-bar.ts`: as proporções da barra.
- Testes: `backend/tests/reports/test_allocation.py` e
  `frontend/tests/reports/allocation-bar.test.mjs`.

A API devolve todos os grupos e classes, em ordem fixa, até os zerados. Os
investimentos vêm do maior para o menor.
