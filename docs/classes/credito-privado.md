# Crédito privado: debêntures, CRI e CRA

Dívida de empresas e certificados de recebíveis. O dono registra compras e
vendas; juros, amortizações, vencimento e valores vêm de dados públicos. Os
dois grupos dividem formulário, página e código, mas são avaliados de jeitos
diferentes:

| | Debênture | CRI e CRA |
| --- | --- | --- |
| Código | do SND, como `IPIPA6` | CETIP, como `CRA019003V2` |
| Cadastro | SND | informe mensal das securitizadoras à CVM |
| Valor | curva da compra, por dia | valor por certificado, uma vez por mês |
| Pagamentos | eventos do SND, no dia | informe mensal, no último dia do mês |
| Pagamento digitado | não aceita | juros e amortização |
| IR para pessoa física | regressiva; isenta se incentivada | isento |
| Mercado no banco | `SND` | `CETIP` |

As fontes, a frequência e os limites delas estão em
[Dados de mercado](../dados-de-mercado.md).

## Busca

A debênture é achada por código, emissor ou ISIN; o CRI ou CRA, por código
CETIP, ISIN ou securitizadora. Todas as palavras têm de aparecer, sem diferença
de acento, e vêm até 20 resultados. O código exato vem primeiro; depois, nas
debêntures, as registradas e as de vencimento mais longo, e, nos certificados,
os de informe mais recente.

Enquanto o cadastro não foi baixado, a busca avisa e pede para tentar de novo.
Na venda pelo menu, a lista traz só os títulos em carteira.

O cadastro é copiado para o título no registro e a cada atualização. Assim a
posição não depende de os arquivos estarem na máquina.

## Operações

| Operação | Na tela | Vale para |
| --- | --- | --- |
| `purchase` | Compra | todos |
| `sale` | Venda | todos |
| `interest` | Pagamento, Juros | CRI e CRA |
| `amortization` | Pagamento, Amortização | CRI e CRA |

Cada compra é um **lote**, com quantidade e custo (preço × quantidade +
custos). A venda sai dos lotes mais antigos (PEPS), só dentro do mesmo
portfólio e da mesma plataforma, e os custos dela saem do valor recebido.

### Validações

- A plataforma tem de ser em reais e a data não pode ser futura. O formulário
  só aceita dia útil bancário; a API não confere isso.
- Compra e venda têm de ser antes do vencimento.
- Debênture não pode ser comprada antes da data de emissão.
- A venda não pode passar da quantidade em carteira na data, nem vir depois do
  resgate do título.
- Salvar, corrigir ou excluir refaz o histórico: se uma venda posterior deixar
  de caber, a mudança é recusada.

## Valor

### Debênture: curva da compra

Parte do PU na curva da emissão (valor nominal mais juros da taxa da emissão,
do SND) e o ajusta pelo preço pago:

- no dia da compra, a debênture vale o que se pagou;
- a razão entre o preço pago e o PU da emissão vai a 1 até o vencimento, de
  forma geométrica pelos dias corridos que faltam;
- quem comprou no PU da emissão fica na curva da emissão.

Assim, uma compra com deságio ganha a taxa da própria compra, e não um lucro no
primeiro dia. É uma estimativa: a conta exata descontaria cada pagamento futuro
pela taxa da compra. Também não é preço de mercado. O preço indicativo da
ANBIMA é guardado, mas não usado: o histórico público só cobre os últimos dias.

Enquanto o PU não foi importado, vale o preço pago. Se a curva da compra e a da
emissão diferem 0,1% ou mais, o resumo mostra as duas.

### CRI e CRA: valor informado

Vale o valor por certificado do informe, contado no último dia do mês e
repetido até o próximo. Um informe anterior à compra não conta: até o primeiro
posterior, vale o preço pago. A securitizadora às vezes paga sem informar o
pagamento, mas já informa o valor novo; por isso o valor dela prevalece sobre
uma curva calculada.

A taxa do certificado é mostrada, mas não entra no valor. Ela é lida do texto do
informe quando dá para entender; a API também aceita `indexer` e `rate`
digitados, que o formulário não pede.

## Pagamentos e eventos

Os pagamentos são por unidade e entram sozinhos.

| Evento | Efeito |
| --- | --- |
| Juros, prêmio, participação, evento genérico | renda |
| Amortização, também extraordinária, e resgate parcial antecipado | devolve parte do custo; o resto é renda |
| Vencimento e resgate total antecipado | paga e fecha os lotes |
| Incorporação de juros | nada em dinheiro |
| "Não liquidado" (o emissor não pagou) | não é recebido; vira aviso |

**Quem recebe.** Na debênture, quem comprou antes do dia do pagamento. No CRI e
no CRA o informe diz só o mês: recebe, no último dia, quem já tinha o
certificado antes do dia 1º e ainda o tem.

**Amortização.** O custo devolvido é a proporção do valor pago sobre o valor da
unidade na véspera: na debênture, o PU da curva da emissão; no certificado, o
último valor informado antes.

**Vencimento.** A debênture fecha quando o SND traz o evento; a data sozinha
não a encerra. No CRI e no CRA, sem pagamento de encerramento informado, o
Cotinga encerra na data pelo último valor, marcado como "valor estimado".

**Pagamento em atraso.** Se um evento genérico liquidado aparece até 120 dias
depois de um pagamento não liquidado, ele conta como o atrasado: o alerta sai e
a explicação fica em "Sobre o cálculo".

### Pagamento digitado (CRI e CRA)

Serve para o que falta no informe. O valor é por certificado e substitui o do
informe quando é do mesmo mês, tipo, portfólio e plataforma. Vale para todos os
certificados comprados antes da data naquela plataforma: a quantidade digitada
fica no registro, mas a posição usa a que havia em carteira. Sem certificado
anterior à data, o pagamento não tem efeito.

### Avisos

| Aviso | Quando |
| --- | --- |
| Pagamento não liquidado | o SND marca que o emissor não pagou |
| Valor caiu sem pagamento | queda acima de 2% no mês, mesma quantidade, nada informado |
| Salto do valor | mudança acima de 20% de um mês para o outro |

Os dois últimos são só de CRI e CRA. O de queda abre o formulário de pagamento
já no fim do mês. O salto pode ser erro no informe: o valor conta mesmo assim,
e o aviso pede para conferir no extrato.

## Imposto

São isentos para pessoa física CRI, CRA e as debêntures incentivadas (Lei
12.431), marcadas assim no cadastro do SND. As demais seguem a
[tabela regressiva e o IOF dos títulos bancários](titulos-bancarios.md#imposto),
contados desde cada compra:

- o IR incide sobre os juros, a parte de renda da amortização e o ganho na
  venda, no vencimento ou no resgate;
- o IOF só entra na venda, nos primeiros 29 dias.

Na venda, o formulário sugere IR e IOF e vale o que for salvo. Nos pagamentos
automáticos conta a estimativa. Num pagamento digitado vale o IR informado; em
branco, o estimado (zero, por ser isento). Os resultados aparecem antes do
imposto. Para a declaração, veja
[Imposto de renda](../telas/imposto-de-renda.md).

## Formulário

Abre pelo menu de registro em `/investments`, opções "Debênture" e "CRI e CRA",
ou por "Registrar operação" na página do título. A aba "Pagamento" só aparece
na página de um CRI ou CRA, na edição de um pagamento ou por endereço
preenchido.

**Preço sugerido.** Na debênture, o PU da curva da emissão no dia ou no último
dia até uma semana antes, do que está guardado ou, na falta, do SND. No CRI e
no CRA, o valor do mês da data ou do último anterior. Sem preço, digite o da
nota. Trocar a data ou o título busca a sugestão de novo, por cima do preço que
estava no campo: confira antes de salvar.

**Venda.** Mostra a quantidade em carteira e o valor na data. "Vender tudo"
deixa o servidor calcular a quantidade. Com o título em mais de uma plataforma,
é preciso escolher de qual sai.

**Edição.** Não muda o título nem separa compra, venda e pagamento; num
pagamento, dá para trocar juros por amortização.

Um endereço abre o formulário preenchido, sem salvar
(`/investments?register=debentures&...` ou `register=securitized`). Os campos
estão em `frontend/lib/investments/register-link.ts`.

## Página do título

Fica em `/investments/[id]`, com filtro opcional de portfólio e plataforma.

| Parte | O que mostra |
| --- | --- |
| Avisos | os da tabela acima |
| Resumo, em carteira | bruto e de onde vem o preço, investido, resultado antes do IR e líquido estimado |
| Resumo, encerrado | total resgatado, investido, resultado depois do imposto e retidos |
| Gráfico | valor ao longo do tempo, com operações e pagamentos; pede dois pontos |
| Compras | cada lote: investido, bruto, rendimento, juros recebidos, IR e líquido |
| Histórico | compras, vendas e pagamentos |
| Sobre o cálculo | as regras e os avisos do título |

Só se edita ou exclui o que foi digitado; o pagamento automático é calculado.
"Juros recebidos" é bruto e soma tudo o que o lote recebeu, inclusive
amortização. O percentual do resultado é encadeado no tempo: entrada e saída de
dinheiro não o mudam. Depois do resgate do título, o botão de registrar fica
desligado.

Na [Liquidez](../telas/liquidez.md), os três contam como disponíveis só no
vencimento. Sobre a garantia, veja [Garantias](../telas/garantias.md).

## Atualização

Registrar ou corrigir uma operação pela tela agenda a atualização do título, e
a rodada diária cuida dos demais. A debênture baixa cadastro, PU e eventos,
desde dez dias antes da primeira operação. O CRI e o CRA releem os informes já
guardados e só baixam os anos que faltam; um título que não está em nenhum
informe fica em erro na linha de atualização. Se a atualização falha, o que já
estava guardado continua valendo.

## No código

| Assunto | Onde |
| --- | --- |
| Lotes, valor da unidade e pagamentos | `backend/app/corporate_debt/ledger.py` |
| Registro, preço sugerido e posições | `backend/app/corporate_debt/services.py` |
| Página de detalhes e avisos | `backend/app/corporate_debt/details.py` |
| Atualização | `backend/app/corporate_debt/sync.py` |
| Rotas `/api/corporate-debt` | `backend/app/routers/corporate_debt.py` |
| Campos e validações da entrada | `backend/app/schemas/corporate_debt.py` |
| Leitura do SND, da ANBIMA e da CVM | `backend/app/sources/corporate_data.py` |
| Tabelas de IR e IOF | `backend/app/core/taxation.py` |
| Criar, corrigir e excluir, comum às classes | `backend/app/core/asset_movements.py` |
| Formulário, busca e página | `frontend/components/corporate-debt` |
| Testes | `backend/tests/corporate_debt/test_corporate_debt.py` |
