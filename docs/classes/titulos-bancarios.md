# Títulos bancários: CDB, RDB, LCI, LCA, LCD e LC

Renda fixa emitida por banco, financeira ou cooperativa. O Cotinga guarda os
termos do título e as operações, e calcula o valor **na curva**: quanto cada
aplicação rendeu pela taxa contratada. Não há preço de mercado nem nada a
baixar por título; a conta usa o CDI e o IPCA já guardados (veja
[Dados de mercado](../dados-de-mercado.md)).

| Sigla | Nome | Tipo no código | IR para pessoa física |
| --- | --- | --- | --- |
| CDB | Certificado de Depósito Bancário | `deposit` | tabela regressiva |
| RDB | Recibo de Depósito Bancário | `deposit` | tabela regressiva |
| LC | Letra de Câmbio | `security` | tabela regressiva |
| LCI | Letra de Crédito Imobiliário | `security` | isento |
| LCA | Letra de Crédito do Agronegócio | `security` | isento |
| LCD | Letra de Crédito do Desenvolvimento | `security` | isento |

## O que identifica um título

Duas aplicações são do mesmo título quando têm os mesmos termos:

- produto;
- emissor (raiz do CNPJ, 8 dígitos);
- indexador e taxa;
- vencimento;
- liquidez diária (sim ou não);
- se foi comprado no mercado secundário.

Cada aplicação é um **lote**, que rende desde a própria data. Mudou um termo, é
outro título. No mercado secundário a taxa fica fora da identidade: ela é de
cada compra.

Nas listas, títulos do mesmo produto, emissor e indexador se juntam numa linha
que se expande, por exemplo "CDB Alfa · % do CDI". Com um título só, a linha é
comum.

### Emissor

O emissor vem do cadastro trimestral do Banco Central. A busca é por nome ou
CNPJ e só mostra instituições de segmentos que emitem esses papéis, primeiro as
que estão em funcionamento. Cada palavra digitada tem de começar uma palavra do
nome.

O título guarda o emissor como o cadastro o descrevia na data da primeira
aplicação registrada: o último trimestre até ela ou, na falta, o seguinte.
Se o emissor não está no cadastro, só é aceito quando já existe um título dele
registrado.

O conglomerado define o limite da garantia: veja
[Garantias](../telas/garantias.md).

## Curva

O valor de R$ 1 aplicado num dia é `G(hoje) / G(dia da aplicação)`, em que `G`
é o índice do título:

| Indexador | A taxa digitada | Como rende |
| --- | --- | --- |
| `prefixado` | % ao ano | `(1 + taxa)^(1/252)` por dia útil |
| `cdi` | % do CDI (100 = 100%) | `1 + CDI do dia × percentual` por dia útil |
| `cdi_spread` | % ao ano sobre o CDI | `(1 + CDI do dia) × (1 + taxa)^(1/252)` |
| `ipca` | taxa real, % ao ano | IPCA × `(1 + taxa)^(1/252)` por dia útil |

- O rendimento de um dia útil aparece no dia útil seguinte. Fim de semana e
  feriado repetem o valor anterior. Para CDB prefixado ou ligado ao CDI,
  a carteira e o gráfico mantêm a data do último dia útil, sem criar um
  preço no fim de semana ou feriado. Operações e vencimentos conservam
  suas datas. O prazo para IR e IOF continua em dias corridos.
- Os dias úteis passados são os dias da série do CDI; fora dela, vale o
  calendário nacional.
- Depois do último CDI publicado, ele se repete. Sem CDI no começo do período,
  esses dias rendem zero. Nos dois casos a página avisa.
- O IPCA segue a NTN-B: o índice muda no dia 15 e, entre dois dias 15, cresce
  pro rata por dias corridos. De um dia 15 ao seguinte vale o IPCA do mês em
  que o período começa. Mês sem IPCA publicado repete o último e se corrige
  quando ele sai.

## Operações

| Operação | Na tela | O que se informa |
| --- | --- | --- |
| `application` | Aplicação | valor aplicado, ou quantidade, PU e taxa (secundário) |
| `redemption` | Resgate | valor bruto, ou quantidade e PU (secundário); IR e IOF |
| `full_redemption` | Resgate total | valor bruto que o banco pagou; IR e IOF |

O vencimento não se registra: é calculado.

### Resgate

O resgate sai dos lotes mais antigos primeiro (PEPS), só dentro do mesmo
portfólio e da mesma plataforma, cada lote pelo valor na curva.

- **Parcial**: não pode passar do valor na curva, com folga de 0,5% mais R$ 1
  para o arredondamento do banco. A um centavo ou menos do total, ou acima
  dele dentro da folga, fecha a posição.
- **Total**: fecha todos os lotes pelo valor informado, mesmo diferente da
  curva. É o caso do resgate antecipado pelo preço do banco, ou do pagamento do
  FGC.

### Compra no mercado secundário

Marque "Comprado no mercado secundário" quando a nota traz quantidade, preço
unitário (PU) e taxa de compra, com ágio ou deságio sobre a curva do emissor.

- A taxa é a da compra. A taxa e a data da emissão raramente são conhecidas.
- O lote parte do PU pago e rende pela taxa da própria compra; o ágio ou
  deságio já está nela.
- A venda é por quantidade e PU, com os lotes mais antigos primeiro. O ganho é
  o recebido menos o preço pago, diga a curva o que disser.
- O resgate total continua sendo um valor em reais.

Um título é operado sempre do mesmo jeito: por valor ou por quantidade e PU.

### Vencimento

No dia do vencimento, tudo o que resta é resgatado pelo valor na curva, com IR
e IOF estimados. O vencimento calculado não pode ser editado.

Em **Encerrados**, abra o título e use **Registrar operação** para lançar
aplicações ou resgates com data anterior ao vencimento. O Cotinga recalcula
o saldo resgatado no vencimento. Se um resgate anterior zerou a posição,
o vencimento deixa de aparecer no histórico.

### Liquidez e carência

Só há o campo **Liquidez diária**. O Cotinga não registra prazo de carência nem
impede resgate antes do vencimento num título sem liquidez diária: o dono pode
ter negociado com o banco ou vendido no secundário. O campo serve para a
[Liquidez](../telas/liquidez.md): com ele, o dinheiro conta como disponível no
dia útil; sem ele, só no vencimento.

### Validações

- A plataforma tem de ser em reais.
- A data não pode ser futura e tem de ser anterior ao vencimento. O formulário
  só aceita dia útil bancário; a API não confere isso.
- O vencimento tem de ser depois da aplicação, no máximo cerca de 40 anos.
- Prefixado e % do CDI exigem taxa maior que zero. Nos outros dois, zero vale.
- Salvar, corrigir ou excluir refaz o histórico: se um resgate posterior deixar
  de caber, a mudança é recusada.

## Liquidação do emissor

Quando o título tem a data do decreto de liquidação extrajudicial
(`liquidated_on`, nos metadados do instrumento):

- ele para de render nesse dia;
- se há um resgate total a partir do decreto, passa a valer, desde o decreto, o
  que esse resgate pagou;
- sem esse resgate, fica congelado no valor da curva no dia do decreto.

Nenhuma tela ou rota grava essa data; o código só a lê e a preserva. Um emissor
que deixa de constar como "em funcionamento" gera um aviso na página, mas não
congela o título.

## Imposto

IR e IOF incidem sobre o ganho de cada lote: primeiro o IOF, depois o IR sobre
o que sobra. Prejuízo não gera imposto. LCI, LCA e LCD não têm nenhum dos dois
na conta.

| Dias desde a aplicação | IR |
| --- | --- |
| até 180 | 22,5% |
| de 181 a 360 | 20% |
| de 361 a 720 | 17,5% |
| acima de 720 | 15% |

O IOF vale até o 29º dia e cai de 96% do ganho (primeiro dia) a 3% (29º). A
partir do 30º é zero. As tabelas estão em `backend/app/core/taxation.py`.

No resgate, o formulário sugere IR e IOF e o dono ajusta ao extrato: o que for
salvo é o que conta. No vencimento conta a estimativa. Os resultados são
mostrados antes do imposto; o retido só sai quando o resgate acontece. Para a
declaração, veja [Imposto de renda](../telas/imposto-de-renda.md).

## Formulário

Abre pelo menu de registro em `/investments`, opção "CDB, LCI, LCA e outras
emissões bancárias", ou por "Registrar operação" na página do título.

- **Aplicação pelo menu**: pede produto, rentabilidade, emissor, taxa,
  vencimento, liquidez diária, secundário, portfólio (se houver mais de um),
  plataforma, data e valor.
- **Aplicação pela página do título**: os termos já estão fixos. No secundário,
  pede a taxa da nova compra.
- **Resgate**: oferece só títulos em carteira e só as plataformas que os têm.
  Mostra o valor na curva na data. "Resgatar tudo" preenche esse valor e marca
  o resgate total; dá para trocar pelo que o banco pagou.
- **Edição**: muda data, lugar, valores e, no secundário, a taxa da compra. Não
  muda o tipo da operação nem os termos. Para corrigir um termo, exclua a
  operação e registre de novo.

Um endereço pode abrir o formulário preenchido
(`/investments?register=bank-securities&...`), sem salvar nada. Com quantidade
e preço, ele abre como compra no secundário. Os campos estão em
`frontend/lib/investments/register-link.ts`.

## Página do título

Fica em `/investments/[id]`, com filtro opcional de portfólio e plataforma.
Não há seção de cadastro do emissor, conglomerado e garantidor nessa página;
a cobertura pode ser consultada em [Garantias](../telas/garantias.md).

| Parte | O que mostra |
| --- | --- |
| Resumo, em carteira | valor bruto na curva, investido, resultado antes do IR e líquido estimado |
| Resumo, encerrado | total resgatado, investido, resultado depois do imposto e retidos |
| Gráfico | valor na curva por dia útil; preço de R$ 1.000 aplicados no primeiro dia ou, no secundário, o PU da primeira compra |
| Aplicações | cada lote aberto: investido, bruto, rendimento, imposto estimado e líquido |
| Histórico | operações, com editar e excluir, e o vencimento calculado |
| Sobre o cálculo | as regras e os avisos do título |

- O resultado soma o realizado nos resgates e o que ainda está em carteira. Por
  isso pode diferir de "bruto menos investido"; uma nota explica quando há
  resgate.
- O percentual é encadeado dia a dia (time-weighted). Entrada e saída de
  dinheiro não o mudam, e a aplicação só passa a render no dia útil seguinte.
  O cálculo inclui o resgate automático na data do vencimento, mesmo em
  fim de semana ou feriado. Em Encerrados, o percentual já desconta IR e IOF.
- O valor projetado no vencimento é bruto e repete o último CDI ou IPCA.
- O gráfico de um título encerrado termina cinco dias úteis depois do fim.
- A variação do dia só aparece quando não houve operação desde o dia útil
  anterior; no dia da aplicação, por exemplo, aparece um traço. A linha
  do grupo mostra a variação dos títulos que têm uma.
- No secundário, a tabela mostra valores em reais: quantidade, PU e taxa de
  cada compra vêm na API, mas não aparecem nela.

## No código

| Assunto | Onde |
| --- | --- |
| Termos, curva, lotes e vencimento | `backend/app/bank_securities/ledger.py` |
| Registro, posições e encerrados | `backend/app/bank_securities/services.py` |
| Página de detalhes | `backend/app/bank_securities/details.py` |
| Rotas `/api/bank-securities` | `backend/app/routers/bank_securities.py` |
| Campos e validações da entrada | `backend/app/schemas/bank_securities.py` |
| Cadastro de emissores | `backend/app/sources/bank_issuers.py` |
| Criar, corrigir e excluir, comum às classes | `backend/app/core/asset_movements.py` |
| Formulário e página | `frontend/components/bank-securities` |
| Testes | `backend/tests/bank_securities/test_bank_securities.py` |

O instrumento fica no mercado `BANCO`, com os termos em `metadata_json`. Uma
operação por valor é gravada como quantidade igual ao valor e preço 1.
