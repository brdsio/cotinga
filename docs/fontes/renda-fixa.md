# Fontes de renda fixa

Tesouro Direto, debêntures, CRI, CRA e o cadastro dos bancos emissores. As
regras gerais de atualização estão em
[Dados de mercado](../dados-de-mercado.md); CDI e IPCA, em
[Índices](indices.md).

## Tesouro Direto

Três CSVs do Tesouro Transparente, sob
`https://www.tesourotransparente.gov.br/ckan/dataset/`. Cada um traz a história
inteira e é baixado inteiro.

| Arquivo | Conteúdo | No cache |
|---|---|---|
| `precotaxatesourodireto.csv` | taxas e preços da manhã, por título e dia, desde 31/12/2004 | `prices.parquet` |
| `cupomjurostesourodireto.csv` | cupom pago por título | `coupons.parquet` |
| `vencimentostesourodireto.csv` | valor pago no vencimento e parcelas mensais do Educa+ e do Renda+ | `maturities.parquet` |

Os endereços completos estão em `backend/app/sources/tesouro_direto.py`.

**Atualização.** Cada arquivo é pedido de novo após 12 horas. O de preços,
enquanto não traz o pregão da rodada, após 1 hora.

**Falhas.** Com cópia, ela continua em uso. Sem cópia, o título fica em erro
até a próxima tentativa. O conteúdo recebido não é conferido: uma resposta de
sucesso sem linhas válidas substitui a cópia até o download seguinte.

**Leitura.**

- O catálogo de títulos sai do arquivo de preços: um título é o tipo mais o
  vencimento. O código é a sigla do Tesouro com a data (`NTNB-20350515`).
- O preço de **venda** avalia a posição, pois é o que o Tesouro paga. O preço
  base não é usado, porque antes de 2021 era outra referência.
- Preço de compra zero quer dizer que o título não foi ofertado no dia. Taxa
  zero é válida.
- O preço de compra perde o cupom um pregão antes do de venda.
- O arquivo de cupons só é completo a partir de meados de 2012. Antes, traz
  apenas o último cupom de cada título.
- O preço de um dia é o do dia ou o último dos 7 dias anteriores.

O uso desses dados está em [Tesouro Direto](../classes/tesouro-direto.md).

## Debêntures

### SND

O Sistema Nacional de Debêntures exporta texto separado por tabulação, em
`https://www.debentures.com.br/exploreosnd/consultaadados`:

| Consulta | Conteúdo | Quando |
|---|---|---|
| `/emissoesdedebentures/caracteristicas_e.asp` | cadastro de todas as debêntures: emissor, vencimento, índice, taxa e incentivo da Lei 12.431 | cópia com mais de 12 horas |
| `/emissoesdedebentures/puhistorico_e.asp` | PU na curva por dia, de um código | a cada sincronização do papel |
| `/eventosfinanceiros/pudeeventos_e.asp` | pagamentos por debênture e se foram liquidados | a cada sincronização do papel |

O cadastro fica em `snd_registry.parquet`; um cadastro vazio não substitui o
anterior. PU e eventos não passam pelo cache em arquivo: vão direto para o
banco, no próprio instrumento. Se o SND falha, a sincronização do papel termina
em erro e os dados anteriores permanecem.

A marcação diária é o PU da curva. No formulário, o preço sugerido é o da
curva no dia ou o último dos 7 dias anteriores; sem ele, o investidor digita o
da nota.

### ANBIMA

`https://www.anbima.com.br/informacoes/merc-sec-debentures/arqs/dbAAMMDD.txt`,
um arquivo por dia útil com taxa, PU e percentual do PU par indicativos.

Só os últimos cinco dias úteis, mais ou menos, ficam publicados. Cada rodada
olha os últimos 10 dias corridos e guarda os que ainda não tem. O histórico
cresce a partir da instalação e não pode ser refeito. Um dia sem arquivo
(feriado, ainda não publicado ou já retirado) é pulado. Uma falha de rede
encerra a busca até a rodada seguinte.

O preço indicativo é **guardado, mas não avalia a posição**: a debênture é
levada pela curva da compra. Ver
[Crédito privado](../classes/credito-privado.md).

## CRI e CRA

Informe mensal das securitizadoras, na CVM, um zip por tipo e por ano desde
2019:

- `https://dados.cvm.gov.br/dados/SECURIT/DOC/INF_MENSAL_CRI/DADOS/inf_mensal_cri_AAAA.zip`
- `https://dados.cvm.gov.br/dados/SECURIT/DOC/INF_MENSAL_CRA/DADOS/inf_mensal_cra_AAAA.zip`

O ano corrente é pedido de novo após 12 horas. Um ano cuja cópia foi feita
depois de ele terminar não é mais baixado. Uma falha não afeta os outros anos,
e a cópia existente serve.

A série é identificada pelo código CETIP. De cada mês ficam quantidade, valor,
juros, amortização e valor integralizado; se o mês tem várias versões, vale a
maior.

**Valor unitário ou total.** O formulário da CVM é preenchido dos dois jeitos,
às vezes pela mesma série. Cada mês é decidido pela maioria de três indícios:

1. o valor integralizado está perto do valor informado ou dele vezes a
   quantidade;
2. os juros do mês dão um rendimento plausível (0,05% a 25%) por só uma das
   leituras;
3. a divisão pela quantidade daria menos de R$ 0,50 por certificado, o que
   aponta para valor unitário.

Um mês sem maioria segue a leitura mais próxima da do mês decidido mais
vizinho. Uma série sem nenhum indício é lida como total.

**Taxa.** É texto livre. São entendidas as formas "% do CDI", "CDI + x%",
"IPCA + x%" e prefixada. IGP-M, TR e as que juntam percentual do CDI e spread
ficam sem taxa para a curva.

Pagamentos podem faltar no informe: o valor cai e nada é declarado. O
investidor pode registrá-los pelo extrato.

## Instituições financeiras

O cadastro do IF.data, do Banco Central, dá o emissor de um título bancário e
o seu conglomerado, usado no [limite do FGC](../telas/garantias.md):

`https://olinda.bcb.gov.br/olinda/servico/IFDATA/versao/v1/odata/IfDataCadastro(AnoMes=@AnoMes)`

É um arquivo por trimestre, desde março de 2000.

- **Atualização**: a cada rodada, do trimestre mais recente para o mais
  antigo, só o que falta ou venceu. Um trimestre é pedido de novo após 7 dias
  e torna-se definitivo quando a cópia é feita mais de 183 dias depois do fim
  dele.
- **Ainda não publicado**: a resposta vem vazia, e o trimestre volta a ser
  pedido após 12 horas.
- **Falhas**: três tentativas por trimestre. O serviço costuma responder erro
  500 por longos períodos; depois de três trimestres seguidos com falha, o
  resto fica para a próxima rodada.

Todos os trimestres são guardados porque uma instituição liquidada deixa o
conglomerado. O grupo numa data é o do último trimestre encerrado até ela: o
conglomerado financeiro, na falta dele o prudencial e, sem nenhum, a própria
instituição. Cooperativas e bancos cooperativos são cobertos pelo FGCoop; os
demais, pelo FGC.

A busca do formulário mostra só os segmentos que emitem títulos a
investidores. O preço desses títulos não vem daqui: ver
[Títulos bancários](../classes/titulos-bancarios.md).

## No código

- `backend/app/sources/tesouro_direto.py` e
  `backend/app/government_bonds/sync.py`
- `backend/app/sources/corporate_data.py` e
  `backend/app/corporate_debt/sync.py`
- `backend/app/sources/bank_issuers.py`
- Testes: `backend/tests/government_bonds/`, `backend/tests/corporate_debt/` e
  `backend/tests/bank_securities/`
