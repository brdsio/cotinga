# Índices de referência

Séries que comparam a carteira com o mercado nos gráficos e que corrigem os
títulos pela curva. Ficam no banco (`benchmark_quotes`), um valor por dia, como
a fonte publica. As regras gerais de atualização estão em
[Dados de mercado](../dados-de-mercado.md).

## Séries e fontes

| Índice | Código | Fonte | Valor guardado |
|---|---|---|---|
| CDI | `cdi` | Banco Central, SGS 12 | taxa do dia, em % ao dia |
| IPCA | `ipca` | Banco Central, SGS 433 | variação do mês em %, no dia 1º do mês |
| Dólar | `usd` | Banco Central, SGS 1 | PTAX de venda, em R$ |
| Ibovespa | `ibov` | B3, estatísticas do índice | fechamento em pontos |
| Small Caps | `smll` | B3, estatísticas do índice | fechamento em pontos |
| IFIX | `ifix` | B3, estatísticas do índice | fechamento em pontos |
| IMA-B | `imab` | ANBIMA, série histórica | número-índice |
| IMA-B 5 | `imab5` | ANBIMA, série histórica | número-índice |
| IMA-B 5+ | `imab5p` | ANBIMA, série histórica | número-índice |
| IRF-M | `irfm` | ANBIMA, série histórica | número-índice |
| S&P 500 | `spx` | Yahoo Finance, `^SP500TR` | pontos, com dividendos reinvestidos |
| S&P 500 em R$ | `spx_brl` | calculado | não é guardado |

Cada índice tem uma fonte só; não há substituta.

### Endereços

- **Banco Central**:
  `https://api.bcb.gov.br/dados/serie/bcdata.sgs.{série}/dados`, em JSON, com
  `dataInicial` e `dataFinal`. Cada pedido cobre no máximo dez anos.
- **B3**:
  `https://sistemaswebb3-listados.b3.com.br/indexStatisticsProxy/IndexCall/GetPortfolioDay/{parâmetros}`,
  com os parâmetros em JSON codificado em base64. Um pedido por ano; a
  resposta é uma tabela de dia por mês.
- **ANBIMA**:
  `https://s3-data-prd-use1-precos.s3.us-east-1.amazonaws.com/arquivos/indices-historico/{índice}-HISTORICO.xls`,
  com `IMAB`, `IMAB5`, `IMAB5MAIS` ou `IRFM`. Apesar da extensão, é um
  `.xlsx`. Vem sempre a história inteira.
- **Yahoo**: `https://query1.finance.yahoo.com/v8/finance/chart/^SP500TR`.
  Entram só as sessões já encerradas.

## Atualização

Uma vez por rodada. A primeira baixa tudo desde 1º de janeiro de 1995; antes
disso os preços estavam em outras moedas. As seguintes partem do último dia
guardado menos 7 dias, para apanhar correções: um valor que mudou é
substituído.

Cada trecho baixado é gravado na hora. Se a fonte cai no meio, a próxima
rodada continua de onde parou.

## Falhas e respostas vazias

- Cada pedido é tentado três vezes, com esperas de 2 e 4 segundos. Uma
  resposta vazia também é repetida.
- Esgotadas as tentativas, o índice fica como está até a próxima rodada, e os
  outros seguem.
- No Banco Central, um 404 quer dizer "sem valores no período" e não é erro.
- O Banco Central às vezes devolve um 304 vazio sem que nada o justifique. A
  tentativa seguinte muda o endereço com um parâmetro que a fonte ignora.
- Na B3, um ano anterior ao início do índice vem vazio e é aceito.

## Como cada série é lida

- **CDI**: fator acumulado que começa em 1 no primeiro dia. A taxa de um dia
  rende no dia seguinte, como no índice DI da B3.
- **IPCA**: a taxa do mês é distribuída por igual, em juros compostos, pelos
  dias corridos do mês. O fator vale 1 no fim do primeiro dia e vai até o
  último dia do último mês publicado.
- **S&P 500 em R$**: pontos vezes o dólar PTAX. No feriado de um dos lados,
  vale o último valor dele. A série para no mais antigo dos dois últimos dias.
- **Demais**: como publicados.

## No código

`backend/app/market/benchmarks.py`; testes em
`backend/tests/market/test_benchmarks.py`.
