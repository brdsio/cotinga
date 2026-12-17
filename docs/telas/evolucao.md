# Evolução

A tela `/evolution` mostra quanto a carteira vale, quanto foi aportado e quanto
rendeu, dia a dia, desde a primeira operação. Responde a duas perguntas
diferentes: quanto dinheiro os investimentos fizeram (em reais) e qual foi a
rentabilidade deles (a cota, em %).

O item aparece no menu depois da primeira operação de qualquer classe.

## O que a tela mostra

No alto, o resumo do período escolhido:

| Medida | O que é |
| --- | --- |
| Valor da posição | Valor de mercado no último dia do período |
| Valor investido | Custo do que ainda está em carteira naquele dia |
| Resultado no período | Ganho ou perda em reais, sem contar dinheiro que entrou e saiu |
| Rentabilidade da cota | Variação da cota no período |

Quando houve resgate com imposto no período, o resultado aparece também antes
do IR. A linha "inclui proventos" indica que houve provento.

Abaixo, duas abas:

- **Evolução financeira** (a que abre): o gráfico "Patrimônio", com o valor da
  posição e o aportado líquido, e a tabela "Patrimônio mês a mês".
- **Portfólio**: o gráfico da cota com os índices escolhidos, os gráficos de
  risco e a tabela "Rentabilidade mensal".

Os gráficos têm uma tabela com os números de cada dia.

### Período

Os períodos prontos são: no mês, no ano, últimos 6 meses, últimos 12 meses e
desde o início (o padrão). Também dá para marcar dois dias no calendário.

Todo período é medido a partir do fechamento do primeiro dia escolhido. Nos
períodos prontos, esse dia é o último ponto antes do início: "no ano" parte do
último ponto do ano anterior. De 30/11 a 31/12 é o retorno de dezembro. "Desde
o início" inclui o dia da primeira compra.

Os períodos terminam no último dia da série, não em hoje.

### Endereço

| Parâmetro | Valores | Sem ele |
| --- | --- | --- |
| `portfolio_id` | id do portfólio | todos os portfólios |
| `view` | `portfolio` | aba financeira |
| `period` | `mtd`, `ytd`, `6m`, `12m`, `custom` | desde o início |
| `from`, `to` | datas ISO, com `period=custom` | |

Com "Todos", os fluxos dos portfólios são somados e a cota é calculada sobre a
soma. Não é a média das cotas.

## Como cada dia é calculado

Há um ponto por pregão da B3, mais os dias com operação ou provento.

- **Valor investido**: custo das unidades em carteira. Sobe na compra e cai,
  na venda, pelo custo do que saiu.
- **Valor da posição**: unidades do dia vezes o preço do dia.
- **Aportado líquido**: compras menos vendas, proventos e come-cotas, somados
  desde o início. O imposto final de um resgate é somado de volta. O lucro de
  uma venda ou um provento reaplicado não vira dinheiro novo.
- **Resultado**: valor da posição menos aportado líquido.

Custos da compra entram no valor da compra. Custos da venda saem do valor da
venda. Por isso as taxas são perda, no resultado e na cota.

### Preço de cada classe

| Classe | Valor usado |
| --- | --- |
| Bolsa | Fechamento do dia; hoje, a cotação do momento, se houver |
| Fundos e previdência | Cotas depois do come-cotas vezes a cota da CVM |
| Tesouro Direto | Títulos vezes o preço de venda do dia |
| Títulos bancários | Valor na curva |
| Debêntures, CRI e CRA | Valor calculado pelo ledger da classe |

Dia sem preço repete o último. Na bolsa, o preço repetido é convertido para as
unidades do dia, para que um desdobramento não dobre o valor. Antes do primeiro
preço, vale o da própria operação. Os detalhes estão nas páginas das classes:
[bolsa](../classes/bolsa.md), [fundos](../classes/fundos-e-previdencia.md),
[Tesouro](../classes/tesouro-direto.md),
[títulos bancários](../classes/titulos-bancarios.md) e
[crédito privado](../classes/credito-privado.md).

### Onde a série termina

A série acaba no dia mais recente com preço ou operação. Com preços atrasados,
ela para na data deles, em vez de fingir um dia sem variação. Uma carteira só
de títulos bancários vai até hoje, porque a curva existe todo dia.

## Cota: a rentabilidade ponderada pelo tempo

A cota começa em 1 e só se move com o mercado. Aportar ou vender não a altera
por si só. Isso permite comparar a carteira com um índice, seja qual for o
dinheiro que entrou e saiu.

```text
ganho do dia = valor − valor anterior − compras + vendas + proventos
base do dia  = valor anterior + compras − proventos − compras ao valor do dia
cota do dia  = cota anterior × (1 + ganho / base)
```

O come-cotas entra como venda. Se a base não é positiva, a cota não muda: não
havia dinheiro trabalhando.

Três escolhas explicam a fórmula:

- **Dinheiro que entra trabalha desde o preço pago.** Uma ação comprada a 10 e
  fechada a 11 rendeu no próprio dia. O mesmo vale para o Tesouro, comprado por
  um preço e marcado por outro, e para o crédito privado: a diferença é ganho
  ou perda daquela compra.
- **Fundos e títulos bancários são a exceção.** São comprados pelo valor em que
  são marcados (a cota ou a curva do dia). Esse dinheiro nada rende no dia e só
  entra na base no dia seguinte, para não diluir o retorno do que já estava lá.
- **Provento conta na data ex.** É o dia em que o preço cai por causa dele.
  Contar no pagamento mostraria uma perda na data ex e um ganho semanas depois.
  O provento sai da base antes do pregão. Assim, a cota de uma ação sozinha é o
  retorno do preço ajustado por proventos.

### Proventos

Um recebimento registrado conta com o valor dele. Sem registro, o provento é
calculado pelo evento e pelas unidades que davam direito a ele, mesmo que o
pagamento ainda esteja por vir. Um recebimento corrigido à mão prevalece no seu
dia sobre o evento oficial que substituiu o original.

Juros, cupons e prêmios do Tesouro e do crédito privado contam no dia do
pagamento. Num dia fora da série, passam para o ponto seguinte.

### Imposto

A cota é antes do imposto de renda. O come-cotas sai como uma venda, e a cota
acompanha a que o fundo publica. O imposto final de um resgate (IR e IOF
retidos, o come-cotas das cotas resgatadas e, no Tesouro, a taxa de custódia)
sai do resultado do dia, não da cota.

O mesmo cálculo dá o retorno de um investimento ou de um grupo, antes e depois
desse imposto. É o percentual usado nas listas de
[investimentos](investimentos.md), em `GET /api/portfolio/returns`.

## Índices comparados

O botão "Indicadores" liga e desliga as linhas. O CDI vem ligado.

| Grupo | Índices |
| --- | --- |
| Juros e inflação | CDI, IPCA |
| Bolsa | Ibovespa, Small Caps, IFIX |
| Renda fixa | IMA-B, IMA-B 5, IMA-B 5+, IRF-M |
| Exterior | S&P 500, S&P 500 em R$, Dólar |

O S&P 500 é a versão com dividendos reinvestidos. Em reais, é o índice vezes o
dólar PTAX de venda. O CDI e o IPCA são fatores acumulados; o IPCA do mês é
distribuído igualmente pelos dias corridos dele. Fontes e atualização estão em
[dados de mercado](../dados-de-mercado.md).

Cada linha parte do mesmo dia que a cota. Feriado repete o valor anterior.
Depois do último dia guardado, a linha para: uma fonte parada não pode parecer
um mercado parado. A tela avisa quando um índice está mais de 7 dias atrasado
(45 no IPCA, que sai no mês seguinte). Se faltam dados, ela tenta de novo a
cada minuto.

## Risco

Os gráficos são calculados sobre a história inteira e depois recortados no
período escolhido.

| Gráfico | Cálculo |
| --- | --- |
| Drawdown | Distância da cota até o maior valor anterior |
| Volatilidade em 1 ano | Desvio padrão dos últimos 252 retornos diários, vezes √252 |
| Sharpe em 1 ano | Retorno de 252 pontos menos o do CDI, dividido pela volatilidade |

Volatilidade e Sharpe só aparecem com mais de 252 pontos de história. O Sharpe
usa o CDI mesmo com a linha dele desligada.

## Tabelas mensais

**Rentabilidade mensal** encadeia a cota do fim de um mês ao fim do seguinte,
com o total do ano e o acumulado. Cada índice ligado ganha uma linha:

- "CDI +": o excesso composto, `(1 + carteira) / (1 + CDI) − 1`.
- "vs. Ibovespa" e os demais: diferença simples, em pontos percentuais.

Não há "% do CDI", porque a razão explode num mês de CDI perto de zero. Os dois
lados são medidos até o último dia do índice, nunca em dias diferentes.

**Patrimônio mês a mês** está em milhares de reais. "Variação do patrimônio" é o
resultado do mês, com proventos e sem aportes. "Aplicações e resgates" são as
compras menos as vendas; proventos e come-cotas ficam de fora.

## Limitações

A própria tela lista as que se aplicam à carteira:

- Investimento em outra moeda fica fora: não há conversão cambial.
- Provento a receber sem valor líquido conhecido fica fora.
- Ativo sem nenhum preço importado é valorizado pelo preço da operação.

Outras, por construção:

- A cota não desconta o IR da bolsa, pago por DARF, nem o imposto que ainda
  incidiria sobre o que está em carteira.
- Só investimentos entram. Dinheiro parado na corretora, não.

## No código

- `backend/app/investments/evolution.py`: a série, os períodos e o cache.
- `backend/app/core/time_weighted.py`: o encadeamento da cota.
- `backend/app/market/benchmarks.py`: os índices.
- `backend/app/routers/reports.py`: `GET /api/portfolio/evolution`,
  `GET /api/portfolio/returns` e `GET /api/benchmarks`.
- `frontend/components/reports/portfolio-evolution-view.tsx`,
  `portfolio-risk.tsx` e `monthly-flows-table.tsx`: a tela.
- `frontend/lib/reports/portfolio-evolution.ts`, `portfolio-risk.ts` e
  `benchmarks.ts`: recortes, risco e comparações.
- Testes: `backend/tests/investments/test_evolution.py` e
  `frontend/tests/reports/`.

O backend só lê: nenhum recebimento é gravado ao abrir a tela, que assim não
espera uma sincronização em curso. O último resultado de cada usuário e
portfólio fica em memória e vale enquanto não mudam o dia, as operações, os
preços, os eventos, os recebimentos, as cotações, o cadastro dos ativos, o CDI
ou o IPCA (`evolution_version`). Uma nova dependência do cálculo tem de entrar
nessa lista.

A tela pede a história inteira e recorta os períodos no navegador. A API também
aceita `period` (`1m`, `6m`, `12m`, `ytd`, `all`) e devolve os pontos do período
mais o anterior a ele. É o que usa a ferramenta do [MCP](../mcp.md).
