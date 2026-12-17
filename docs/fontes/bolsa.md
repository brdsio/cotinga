# Fontes da bolsa

Preços, códigos, eventos e proventos de ações, units, fundos listados, ETFs e
BDRs. As regras gerais de atualização estão em
[Dados de mercado](../dados-de-mercado.md); o efeito disso na posição e no
imposto, em [Bolsa](../classes/bolsa.md).

## Ordem de preferência

| Dado | Da mais forte para a mais fraca |
|---|---|
| Fechamento do dia | COTAHIST, Yahoo |
| Preço do momento | Yahoo |
| Desdobramento, grupamento, bonificação | página da companhia na B3, Yahoo, estimativa pelo preço no COTAHIST |
| Provento em dinheiro | documento oficial, Yahoo |
| Valor entre documentos oficiais | CVM e Fundos.NET, depois os dois da B3 |
| Tipo do ativo | investidor, códigos e cadastro da B3, CVM, nome de pregão |

## COTAHIST: preços oficiais

`https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{ano}.ZIP`

Um zip por ano, com todos os pregões de todos os códigos, inclusive os que
deixaram de ser negociados. Fica só o mercado à vista em reais, sem o
fracionário. Os preços são os do dia, sem ajuste por eventos. Lê-se a partir
de **1995**, primeiro ano inteiro do real.

**Quando se baixa.** Um ano encerrado, uma vez. O corrente é baixado inteiro
outra vez depois das 21h, quando a B3 publica o dia. Se o arquivo ainda não
saiu, há nova tentativa após 3 horas.

**Ordem dos anos.** O aquecimento, na partida, traz o ano corrente, depois os
anos das operações registradas, do mais novo ao mais antigo, e por fim todos
até 2010. Uma tela que precisa de um ano passa à frente. Anos de 1995 a 2009
só são buscados se alguém os pede.

**Falhas.** Um ano que falha volta a ser tentado após 10 minutos, e os outros
seguem. O corrente, se vencido, continua em uso. Um 404 quer dizer que o ano ainda não tem
arquivo.

**No banco.** Os fechamentos do ativo, e dos códigos que ele já teve,
substituem os do Yahoo nos mesmos dias. Dentro do período publicado, um dia
sem pregão oficial perde o preço de outra fonte, pois o Yahoo repete o
fechamento anterior em feriados. Só os anos cujo arquivo mudou são regravados.

## Yahoo Finance

`https://query1.finance.yahoo.com/v8/finance/chart/{código}.SA`, com barras
diárias, dividendos e desdobramentos.

É a fonte do preço do momento. No restante, adianta o que a B3 ainda não
trouxe e cobre o que ela não tem. Os fechamentos vêm ajustados por
desdobramentos até hoje, e são marcados assim. O fechamento do próprio dia só
vale a partir das 18h.

**Falhas.** Até três tentativas em erro 429, 5xx ou de rede, respeitando o
`Retry-After` até 30 segundos. Se o código não existe no Yahoo, a
sincronização segue com o COTAHIST, e só termina em erro se também não houver
preço oficial. Se o Yahoo está fora do ar, a sincronização do ativo termina em
erro, sem perder o que já estava gravado.

## A sincronização de um ativo

1. **Histórico**: Yahoo, desde a primeira operação ou, se já houve
   sincronização, dos últimos 7 dias cobertos. Lacunas antigas são pedidas de
   novo.
2. **Preços oficiais**: baixa os anos que faltam, atualiza o catálogo,
   classifica o ativo e grava os fechamentos.
3. **Conferência**: operações registradas antes de o ano chegar são
   verificadas.
4. **Avisos**: busca os avisos do Plantão da B3 e aplica os documentos já
   guardados.
5. **Proventos**: refaz os créditos de cada investidor, se eventos, operações
   ou o dia mudaram.

A cada 30 dias, ou quando se pede um intervalo, tudo é refeito desde a primeira
operação. Um evento do Yahoo que muda no passado também força a releitura
completa. Ao fim, o ativo é entregue à fila de documentos oficiais.

## Catálogo de códigos

Cada ano do COTAHIST alimenta um catálogo com o primeiro e o último pregão de
cada par de código e ISIN. Ele responde, sem rede, a três perguntas.

**O código foi negociado naquele dia?** Uma operação é recusada se não houve
pregão, se o código não existia ou se já não era negociado. Se os anos da
operação até hoje ainda não chegaram, ela é aceita como pendente e conferida
depois. Antes de 1995 não há o que conferir.

**Que códigos são o mesmo papel?** Um código é ligado ao sucessor quando o
novo estreia no pregão seguinte ao último do antigo e:

- tem o mesmo ISIN; ou
- tem o mesmo nome de pregão, a mesma classe e o mesmo mercado, e o preço não
  muda mais que 5%.

Casos ambíguos ficam sem ligação. Com a ligação, as operações do código antigo
passam para o atual e tudo o que era derivado é refeito. A exceção é o ativo
com recebimento confirmado pelo investidor: os dois ficam separados.

**Que código é este nome?** Notas antigas trazem só o nome e a classe. A
sugestão compara com os nomes do dia da nota e segue até o código atual. Se
não achar, consulta o cadastro de companhias da B3.

## Eventos de quantidade

- **Página da companhia na B3** (`stockDividends`, na mesma resposta usada
  para [proventos](#proventos)): tipo, fator e data-com por ISIN.
- **Yahoo**: proporção exata, mas não oficial.
- **COTAHIST**: o código "ex" da especificação (`EB`, bonificação; `EG`,
  grupamento) marca o dia. A proporção é estimada pelo fechamento anterior
  sobre a abertura, arredondada à mais próxima de uma lista de usuais (2, 3,
  4, 5, 10...) se a diferença não passa de 8%. Abaixo de 1,4 nada é estimado:
  uma bonificação de 10% se confunde com a variação do dia.

Eventos de fontes diferentes a até 3 dias um do outro são o mesmo, e só o da
fonte mais forte fica ativo. Os outros permanecem guardados como
substituídos e voltam a valer se aquele for retirado.

Na importação de notas, uma venda maior que a posição leva a consultar essas
três fontes na hora, do COTAHIST já em cache ao Yahoo, antes de perguntar se é
venda a descoberto.

## Proventos

O Yahoo dá só a data ex e um valor, que soma os proventos do dia. Os
documentos oficiais descrevem cada um e, na data ex que cobrem, substituem o
do Yahoo.

| Fonte | Cobre | Traz |
|---|---|---|
| Relatório de Proventos (CVM) | companhias, desde out/2022 | valor, data-com, aprovação, pagamento |
| Aviso aos Cotistas (Fundos.NET) | FIIs | rendimento por cota, data-base, pagamento, isenção |
| Plantão de Notícias (B3) | papéis "ex" no dia, cerca de um ano | tipo, valor, aprovação, pagamento |
| Proventos em dinheiro (B3) | companhias, desde os anos 1990 | tipo, valor, data-com, aprovação |

### De onde vêm

- **CVM**: em `https://dados.cvm.gov.br/dados`, o FCA
  (`/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_AAAA.zip`) liga o código ao CNPJ,
  e o IPE (`/CIA_ABERTA/DOC/IPE/DADOS/ipe_cia_aberta_AAAA.zip`) lista os
  relatórios. O PDF vem do sistema RAD, no link do índice.
- **Fundos.NET**: em `https://fnet.bmfbovespa.com.br/fnet/publico`,
  `/pesquisarGerenciadorDocumentosDados` lista e `/downloadDocumento?id=`
  entrega o XML. O CNPJ do fundo sai do informe mensal da CVM
  (`/FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_AAAA.zip`): vale o que mais vezes
  declarou aquele ISIN.
- **Plantão**: `https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias`, em
  `/ListarTitulosNoticias` e `/Detail`. Busca-se só nas datas ex conhecidas
  pelo Yahoo ou marcadas no COTAHIST, no último ano.
- **Página da companhia**:
  `https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall`,
  em `GetListedSupplementCompany` e `GetListedCashDividends`. O histórico não
  traz ISIN nem pagamento; a lista de recentes completa o que coincide.

Os zips da CVM do ano corrente e do anterior são pedidos de novo após 20
horas; os mais antigos, após 30 dias.

### A fila de documentos

CVM, Fundos.NET e página da companhia têm uma fila própria, com **um documento
por fonte a cada 2 segundos**. Só entra o que foi negociado pelos investidores:

- relatórios e avisos desde 120 dias antes da primeira operação;
- a página de cada companhia, uma vez por dia.

Fundos e BDRs não têm relatório da CVM nem página de companhia.

Sem nada a buscar, uma fonte descansa 15 minutos, ou até a próxima operação
registrada. O RAD recusa clientes que não parecem um navegador, e por isso
usa-se uma conexão com a assinatura do Chrome. Diante de uma recusa, a CVM
pausa 10 minutos, e nem uma operação nova encurta a espera.

| Falha | Nova tentativa |
|---|---|
| Rede, no RAD | 6 segundos |
| Rede, no Fundos.NET | 60 segundos |
| Rede, na página da companhia | 60 segundos |
| Companhia que a B3 não lista | no dia seguinte |
| Plantão sem aviso numa data passada | nenhuma: guarda-se que não havia |

Cada documento é gravado antes de ser aplicado e não é baixado outra vez (a
página da companhia é substituída a cada dia). Quando o leitor de um tipo de
documento muda, as cópias são relidas na partida, sem rede.

### Como viram eventos

- A data ex é a do aviso da B3 ou, sem ele, o primeiro pregão depois da
  data-com.
- Dois documentos de fontes diferentes com a mesma data ex e o mesmo valor
  (diferença de até R$ 0,000001) são o mesmo provento. Vale o valor da CVM ou
  do Fundos.NET, e cada campo que falta vem da fonte seguinte.
- Um relatório reapresentado substitui o anterior, e avisos cancelados são
  ignorados.
- Um evento do Yahoo é substituído se há evento oficial na mesma data ex ou,
  a até 3 dias, com o mesmo total.
- Os créditos automáticos de um evento substituído saem. O que o investidor
  confirmou fica, marcado para revisão.
- O relatório da CVM não diz se é dividendo ou JCP. Sem outra fonte, o tipo
  fica por confirmar.

**IRRF do JCP.** É estimado em 15%, ou 17,5% a partir de 2026, pela mais antiga
entre aprovação e pagamento. Aprovado em 2025 e pago em 2026, fica em 15%, com
aviso para conferir. O informe da corretora prevalece.

## Classificação do ativo

O COTAHIST resolve quase tudo:

| Sinal | Tipo |
|---|---|
| ISIN de ação ou unit, com classe ON, PN ou UNT | ação |
| ISIN de BDR, classe `DR...` ou BDI 34, 35 ou 36 | BDR; BDR de ETF se a classe é `DRE` |
| Classe CI, BDI 12 | FII |
| Classe CI, BDI 13 | Fiagro |
| Classe CI, outro BDI | pelo nome: Fiagro, FII, FIP-IE ou FI-Infra |
| Classe CI, BDI 14, nome sem sinal | ETF, por presunção |

Um código novo demais para o COTAHIST é procurado no cadastro de companhias da
B3, que só reconhece ações e BDRs e exige código e ISIN exatos. Um ativo sem
tipo que aparece nos informes mensais de FII da CVM é marcado como FII. O
Yahoo dá o nome, mas não classifica.

Uma fonte mais fraca não muda o que uma mais forte disse. A classificação
confirmada pelo investidor fica acima de todas, e a divergência é anotada.

Um código que nenhuma fonte conhece é recusado, salvo enquanto o ano da B3
ainda está sendo baixado. A consulta é repetida após 7 dias, ou 1 dia se o
tipo continua desconhecido.

### ETFs de renda fixa

As listas de ETF da B3
(`https://sistemaswebb3-listados.b3.com.br/fundsListedProxy/Search/GetListFunds/`)
dizem quais seguem índice de renda fixa: os da lista `ETF-RF`. Eles têm imposto
na fonte e não entram no DARF da bolsa. O código é comparado pelas quatro
primeiras letras.

São seis listas, baixadas a cada rodada. Só quando todas chegam elas
substituem as guardadas; em falha ou resposta vazia, ficam as anteriores.

## Calendário

Há dois calendários, calculados por regra:

- **B3**: feriados nacionais, véspera de Natal e último dia útil do ano. Até
  2021, também os de São Paulo. Inclui fechamentos avulsos.
- **Nacional (ANBIMA)**: só feriados nacionais. É o dos dias úteis da renda
  fixa e dos bancos.

O dia da Consciência Negra fecha os dois desde 2024. Quando o ano da B3 está
em cache, os pregões do próprio COTAHIST valem no lugar das regras; no ano
corrente, só até o último pregão publicado.

## No código

- `backend/app/sources/b3_history.py` e `backend/app/market/warmup.py`:
  COTAHIST e aquecimento.
- `backend/app/sources/yahoo.py`: Yahoo.
- `backend/app/market/data.py`: a sincronização do ativo e a cotação do
  minuto.
- `backend/app/market/listed_securities.py` e
  `backend/app/market/instrument_merge.py`: catálogo e troca de código.
- `backend/app/market/quantity_events.py`: eventos de quantidade.
- `backend/app/market/official_worker.py` e
  `backend/app/market/official_distributions.py`: fila de documentos e
  proventos.
- `backend/app/sources/cvm_distributions.py`,
  `backend/app/sources/fnet_distributions.py`,
  `backend/app/sources/b3_distributions.py` e
  `backend/app/sources/b3_cash_dividends.py`: leitura de cada documento.
- `backend/app/market/instrument_classification.py` e
  `backend/app/market/listed_funds.py`: tipo do ativo e listas de ETF.
- `backend/app/market/calendar.py`: calendários.
- Testes: `backend/tests/market/` e `backend/tests/sources/`.
