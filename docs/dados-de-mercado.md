# Dados de mercado

O Cotinga busca sozinho, em fontes públicas, os preços, os proventos, os
eventos corporativos, os cadastros e os índices de que os cálculos precisam.
Nenhuma fonte pede chave ou conta. O que sai da máquina é só o que identifica
o ativo (código, CNPJ do fundo ou da companhia, nome de pregão) e datas;
nunca quantidades, valores ou dados do investidor.

Esta página traz o que vale para todas as fontes: onde os dados ficam, a
rodada diária, a fila de atualização e o que acontece quando algo falha. Os
detalhes de cada fonte estão em:

- [Bolsa](fontes/bolsa.md): COTAHIST, Yahoo, catálogo de códigos, eventos de
  quantidade, proventos, classificação, ETFs e calendário.
- [Fundos](fontes/fundos.md): cadastro, cotas diárias, prazos de resgate e
  FIPs da CVM.
- [Renda fixa](fontes/renda-fixa.md): Tesouro Direto, debêntures, CRI, CRA e
  instituições do Banco Central.
- [Índices](fontes/indices.md): CDI, IPCA, dólar, Ibovespa e os demais índices
  de referência.

## Fontes num relance

| Dado | Fonte | Nova consulta |
|---|---|---|
| Preço do momento e histórico provisório da bolsa | Yahoo Finance | a cada minuto no pregão; uma vez por rodada |
| Fechamento oficial da bolsa | B3, COTAHIST | ano corrente, após as 21h de cada dia |
| Proventos e eventos de companhias | B3, página da companhia | uma vez por dia, por companhia |
| Proventos do último ano | B3, Plantão de Notícias | uma vez por data ex |
| Proventos desde out/2022 | CVM, Relatório de Proventos | índice do ano corrente e do anterior a cada 20 h |
| Rendimentos de FII | Fundos.NET | uma vez por dia, por fundo |
| Listas de ETF | B3 | a cada rodada |
| Cadastro de fundos | CVM | 12 h |
| Cotas de fundos | CVM, informe diário | 12 h; 1 h enquanto falta o dia da rodada |
| Prazos de resgate | CVM, extrato de informações | 7 dias |
| Cotas de FIP | CVM, informe quadrimestral | 1 dia |
| Preços e pagamentos do Tesouro Direto | Tesouro Transparente | 12 h; 1 h para preços sem o dia da rodada |
| Cadastro de debêntures | SND | 12 h |
| PU e eventos de debêntures | SND | a cada sincronização do papel |
| Preços indicativos de debêntures | ANBIMA | a cada rodada |
| CRI e CRA | CVM, informe mensal | ano corrente, 12 h |
| Emissores bancários e conglomerados | Banco Central, IF.data | 7 dias, nos trimestres recentes |
| Índices de referência | Banco Central, B3, ANBIMA e Yahoo | a cada rodada |

Os prazos são idades mínimas: o arquivo só é pedido de novo quando algo o
procura (em geral a rodada) e a cópia já passou da idade. Títulos bancários
não têm preço a buscar; são levados pela curva, com os
[índices](fontes/indices.md).

## Onde os dados ficam

**Em arquivos**, na pasta do banco (`data`, ou a de `COTINGA_DATABASE_PATH`):
dados do mercado inteiro, iguais para todos os usuários e sem criptografia.

| Pasta | Conteúdo |
|---|---|
| `data/b3_history/` | `cotahist_AAAA.parquet`, um por ano |
| `data/cvm/` | zips originais: IPE, FCA e informe mensal de FII, um por ano |
| `data/cvm_funds/` | `registry.parquet`, `redemption_terms.parquet`, `inf_diario_fi_AAAA.parquet` e `inf_diario_fi_AAAAMM.parquet` |
| `data/cvm_fip/` | `inf_fip_AAAA.parquet` |
| `data/tesouro_direto/` | `prices.parquet`, `coupons.parquet`, `maturities.parquet` |
| `data/corporate_debt/` | `snd_registry.parquet`, `anbima_debentures_AAAA.parquet`, `cvm_cri_AAAA.parquet`, `cvm_cra_AAAA.parquet` |
| `data/bcb_ifdata/` | `ifdata_cadastro_AAAAMM.parquet`, um por trimestre |

**No banco criptografado**: o que pertence aos instrumentos registrados
(preços diários, preço do momento, eventos, estado da sincronização), as
cópias dos documentos de proventos, o catálogo de códigos da B3, as listas de
ETF, os índices e as rodadas concluídas.

Preços e cotas são guardados como a fonte os publica: texto decimal ou
inteiros em centavos nos arquivos e decimal exato no banco. Os Parquet trazem
nos metadados a versão do formato e a hora em que foram montados. Uma versão
de formato diferente da do código conta como cópia vencida e o arquivo é
montado de novo.

A gravação é feita num arquivo temporário e trocada no fim, então um download
interrompido não estraga a cópia. Os arquivos da B3 e das cotas de fundos têm
ainda uma trava entre processos: dois servidores não montam o mesmo arquivo ao
mesmo tempo, e quem espera desiste após 15 minutos.

### Reconstruir

Um arquivo apagado do cache volta sozinho: na partida, pela cópia instalada
dos pacotes, se houver; senão, por um novo download. Há dois casos em que a
fonte não devolve o passado:

- **Preços indicativos da ANBIMA**: só os últimos cinco dias úteis, mais ou
  menos, ficam publicados. Não apague `anbima_debentures_AAAA.parquet`.
- **Plantão de Notícias da B3**: cerca de um ano. A cópia fica no banco.

### Pacotes de dados

Os [pacotes de dados](pacotes-de-dados.md) trazem os períodos encerrados já
prontos. Na partida, com a sincronização ligada, os arquivos que faltam no
cache são copiados da pasta local `backend/public_data`; os arquivos do
cache têm prioridade.

## Quando a atualização começa

Com `COTINGA_MARKET_DATA_SYNC` desligada (`0`, `false` ou `no`; o padrão é
ligada), nada disso roda: não há cópia dos pacotes, rodada, fila,
documentos nem consulta à B3. Só o formulário de debênture ainda pergunta ao SND
o preço do dia, se o papel não tem preço guardado.

Ligada, os trabalhos de fundo esperam a primeira tela ser servida e mais 5
segundos. Sem nenhuma tela, começam após 30 segundos. Todos rodam no mesmo
processo da API; para não travar as telas, só um trecho pesado de CPU (ler um
arquivo, gravar milhares de linhas) roda por vez. Os downloads correm em
paralelo.

São cinco trabalhos:

| Trabalho | O que faz |
|---|---|
| Rodada diária | baixa os arquivos do dia e sincroniza os ativos |
| Aquecimento da B3 | baixa os anos do COTAHIST antes que alguém precise |
| Documentos oficiais | busca relatórios e avisos de proventos, um a um |
| Pedidos de fora | a cada 10 s, vê os ativos que o [servidor MCP](mcp.md) deixou por sincronizar |
| Versão nova | a cada 6 h, pergunta ao GitHub pela última release do Cotinga |

A consulta de versão tem a sua própria chave, `COTINGA_UPDATE_CHECK`, e não
depende da sincronização. Ela usa
`https://api.github.com/repos/brdsio/cotinga/releases/latest`; um 404 quer
dizer que não há release, e uma falha mantém a última resposta. A resposta
fica só na memória.

## A rodada diária

A rodada traz os preços de um dia. O dia devido vira às **18h30 de São
Paulo**: antes disso é ontem, depois é hoje. O serviço confere a cada 15
minutos. Há uma rodada por dia corrido, inclusive em fins de semana e
feriados; nesses dias, o **pregão da rodada** é o último anterior, pelas
regras do calendário da B3.

### Ordem

1. Todos os downloads são anunciados à tela, que os lista desde o começo.
2. As fontes são baixadas ao mesmo tempo, cada uma na sua sequência (abaixo).
3. Assim que os arquivos de um mercado terminam, os ativos dele entram na
   fila. Os ativos em carteira dos outros mercados podem avançar enquanto
   um download demora.
4. Com a fila vazia, os meses mais antigos que a CVM ainda corrige são
   baixados de novo, em silêncio. Se alguma cota mudou, os fundos são
   sincronizados outra vez.

| Sequência | Etapas | Libera |
|---|---|---|
| Bolsa | códigos renomeados | ativos da bolsa |
| Fundos | cadastro, cotas recentes, prazos de resgate, informes de FIP | fundos e previdência |
| Tesouro | preços do Tesouro Direto | títulos públicos |
| Crédito privado | cadastro do SND, indicativos da ANBIMA, CRI e CRA | debêntures, CRI e CRA |
| Índices | índices de referência | nada espera por eles |
| ETFs | listas de ETF da B3 | idem |
| Emissores | cadastro de instituições do Banco Central | idem |

O COTAHIST do dia corre à parte, na linha do aquecimento da B3, pedido logo
no início da rodada.

### Quando a rodada está completa

A rodada só é dada por concluída quando os três arquivos de preço têm o
pregão dela: o COTAHIST, os preços do Tesouro Direto e as cotas da CVM do mês.
Como a B3 publica às 21h e os outros dois só depois do dia, isso não acontece
às 18h30. Até lá, a cada 15 minutos, o serviço pede de novo apenas os
arquivos que faltam, sem mostrar etapas na tela, e sincroniza o mercado cujo
arquivo avançou. Os limites de 1 hora do Tesouro e da CVM continuam valendo
nessas tentativas.

Um mês novo cujo arquivo da CVM ainda não traz cotas não segura a rodada.

A rodada concluída é gravada no banco. Quem reinicia o servidor no mesmo dia
não a repete, e a tela mostra a hora em que ela terminou. Se a próxima rodada
vence antes de a atual se completar, a nova toma o lugar.

## A fila de atualização

O que a rodada, a tela de Investimentos e o servidor MCP pedem passa por uma
fila só, **um ativo por vez**. São dois tipos de item:

- **cotação** (`quote`): o preço do momento e os fechamentos dos últimos 7
  dias, só para ativos da bolsa;
- **sincronização** (`sync`): histórico, fechamentos oficiais, documentos,
  proventos e conferência das operações.

A ordem de atendimento é:

1. o que está em carteira (`open`) antes do que já foi vendido (`closed`);
2. em cada grupo, cotações antes de sincronizações;
3. a classe: Tesouro, fundos, bolsa, debêntures e, por fim, CRI e CRA;
4. a ordem de chegada.

Os encerrados aguardam todos os ativos em carteira da rodada, inclusive os
que ainda dependem de downloads. Depois do último ativo em carteira há uma
pausa de 5 segundos para a tela recarregar sem disputa.

Um ativo não entra duas vezes pelo mesmo motivo. Uma sincronização substitui a
cotação que esperava pelo mesmo ativo, porque também traz o preço; e uma
cotação não entra se já há sincronização à espera ou se o ativo está sendo
atualizado.

Uma falha fica registrada para o ativo até o próximo sucesso. A mensagem diz o
que falhou, nunca a fonte. Ela não interrompe os demais.

### A cotação do minuto

A tela de Investimentos pede as cotações ao abrir e a cada minuto. O servidor
só põe na fila as que podem ter mudado:

- em dia de pregão, das 10h às 18h30, se a última consulta tem 45 segundos ou
  mais;
- fora disso, uma única vez depois do último fechamento conhecido;
- sempre, se o ativo ainda não tem cotação.

### Sincronizar um ativo só

Registrar ou corrigir uma operação agenda a sincronização do ativo para logo
depois da resposta, sem passar pela fila. O pedido manual de um ativo segue o
mesmo caminho. Uma trava por ativo impede duas ao mesmo tempo: a
segunda desiste.

Cada ativo tem um estado: `pending` (agendado), `syncing` (com a etapa atual),
`ready` ou `error`. O que cada classe faz na sincronização está na página da
fonte.

## Quando algo falha

| Situação | Resultado |
|---|---|
| Fonte fora do ar, com cópia no cache | a cópia antiga serve; nova tentativa na próxima consulta |
| Fonte fora do ar, sem cópia | o ativo fica em erro ou sem preço; nova tentativa na próxima rodada |
| Arquivo ainda não publicado (404) | tratado como ausência, não como erro |
| Resposta vazia ou em outro formato | em geral não substitui a cópia boa; a exceção é o [Tesouro Direto](fontes/renda-fixa.md#tesouro-direto) |
| Uma etapa da rodada falha | as outras seguem, e o mercado dela entra na fila com o que há |
| Um documento não pode ser lido | a cópia é guardada como ilegível e não é baixada de novo |

Muitas fontes tratam a própria falha e seguem com a cópia que têm. Nesse caso
a etapa aparece como feita e o motivo fica só no log. Ela só
aparece em falha quando não há o que usar ou o erro é inesperado.

## API das telas

| Rota | Para quê |
|---|---|
| `GET /api/market-data/activity` | fila, etapas da rodada e estado de cada ativo do investidor |
| `GET /api/market-data/status` | só o estado de cada ativo |
| `POST /api/market-data/refresh` | cotações dos ativos da tela, até 500 |
| `POST /api/market-data/prefetch` | o formulário escolheu uma data: adianta os anos da B3 |
| `POST /api/instruments/{id}/sync` | sincroniza um ativo de novo; aceita início e fim, usados só na bolsa |
| `GET /api/market-calendar` | dias da semana sem pregão (`B3`) ou sem expediente bancário (`ANBIMA`) |
| `GET /api/source-documents/{id}` | a cópia guardada de um documento de provento |

A fila é de todos, mas cada investidor só vê os seus próprios ativos nela. Os
documentos em HTML e XML abrem isolados: o navegador não executa nada do que
trazem.

## No código

- `backend/app/jobs.py`: a rodada, as novas tentativas e a partida dos
  trabalhos de fundo.
- `backend/app/runtime.py`: monta fontes, fila e aquecimento; decide como
  sincronizar cada ativo.
- `backend/app/market/refresh_queue.py`: a fila e o andamento da rodada.
- `backend/app/market/rounds.py`: as rodadas concluídas.
- `backend/app/background.py`: a espera pela primeira tela e a vez da CPU.
- `backend/app/sources/`: um módulo por fonte, sem conhecer carteira nem
  operações.
- `backend/app/market/`: o que é gravado no banco.
- `backend/app/investments/sync.py`: leva fundos, Tesouro e crédito privado à
  sincronização da sua classe.
- `backend/app/routers/market.py` e `backend/app/schemas/market_data.py`: as
  rotas acima.
- Testes: `backend/tests/test_daily_round.py`,
  `backend/tests/market/test_refresh_queue.py` e `backend/tests/sources/`.
