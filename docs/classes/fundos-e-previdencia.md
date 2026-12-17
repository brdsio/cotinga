# Fundos, FIP e previdência

Esta classe cobre fundos de investimento, fundos de participações (FIP) e
planos de previdência (PGBL e VGBL). O investidor registra aplicações e
resgates. O Cotinga acompanha cada aplicação em separado, calcula o
come-cotas, marca a posição pela cota da CVM e estima o imposto.

Cada instrumento é uma série de cotas da CVM: uma classe de fundo ou uma
subclasse. O código é o CNPJ da classe, seguido do código da subclasse quando
há uma (`12345678000190-ABC`). O mesmo código serve a fundo e a previdência; o
que os separa é o produto, `fund` ou `pension`.

De onde vêm o cadastro, as cotas e os prazos:
[dados de mercado](../dados-de-mercado.md).

## Busca no cadastro

A busca aceita nome ou CNPJ, com pelo menos dois caracteres. Ignora acentos e
maiúsculas, exige todas as palavras digitadas e devolve até 20 resultados. A
partir de oito dígitos, um número é lido como o começo de um CNPJ.

- Fundos em funcionamento vêm primeiro; uma classe vem antes das subclasses.
- A busca de fundos nunca mostra previdência, e a de previdência só mostra
  previdência. Os FIPs aparecem na de fundos.
- No resgate aberto pelo menu, a lista traz só os fundos com cotas em
  carteira, com os lugares onde elas estão.
- Enquanto o cadastro da CVM não foi baixado, a tela avisa e pede para tentar
  de novo em instantes.

Ao salvar uma movimentação, o cadastro do fundo é copiado para o instrumento.
A posição e os detalhes não dependem de o arquivo da CVM estar disponível.

## O que se registra

| Campo | Aplicação ou aporte | Resgate |
| --- | --- | --- |
| Fundo, portfólio e plataforma | sim | sim |
| Data da cotização | sim | sim |
| Cota | sim | sim |
| Valor | valor aplicado | valor bruto, ou resgate total |
| Plano (PGBL ou VGBL) e tabela | só previdência | só previdência |
| IR retido | não | sim |
| IOF | não | só fundo |

A data é a da **cotização**, o dia em que o dinheiro vira cota (ou a cota vira
dinheiro), e não a do pedido nem a do pagamento. A cota é a desse dia.

A quantidade de cotas é o valor dividido pela cota, com 12 casas decimais. A
API também aceita a quantidade no lugar do valor. No resgate total, o servidor
toma todas as cotas do plano naquele dia.

### Validações

- A data não pode ser futura. A cota e o valor são maiores que zero.
- A plataforma tem de ser em reais.
- Um fundo de previdência não entra como fundo comum, nem o contrário.
- A previdência exige plano e tabela, inclusive no resgate.
- O resgate não pode passar das cotas que havia no dia, naquele portfólio,
  plataforma e plano.
- Editar ou excluir refaz a conta dali em diante. Excluir uma aplicação que
  sustenta um resgate posterior é recusado.

Há uma tolerância para resgates já salvos: eles podem passar do saldo no
tanto que o come-cotas levou. É o caso de um resgate total registrado antes
de as cotas da CVM chegarem. A leitura nunca falha: o resgate é contado como
total, pelo valor salvo, e a página de detalhes avisa. As cotas a mais mostram
que aquela parte do come-cotas calculado não foi cobrada, e ela não entra no
resultado nem nos impostos.

O mesmo envio repetido não cria duas movimentações. Uma edição feita sobre uma
versão antiga é recusada, com o pedido de recarregar.

## Posição

### Lotes

Cada aplicação é um lote, com data, cota e tabela próprias. O resgate consome
os lotes mais antigos primeiro (PEPS), sempre dentro do mesmo lugar:

- fundo: portfólio e plataforma;
- previdência: portfólio, plataforma, PGBL ou VGBL, e tabela.

Um PGBL regressivo e um PGBL progressivo do mesmo fundo são, portanto, planos
distintos. Resgatar um não mexe no outro.

No mesmo dia, as aplicações entram antes dos resgates, e o come-cotas fecha o
dia.

### Valor e resultado

O valor bruto é a quantidade de cotas vezes a última cota. Enquanto as
primeiras cotas não chegam, a lista usa a cota da última movimentação.

O resultado é **antes do IR**, como a própria cota do fundo. O come-cotas é
imposto pago, não perda: ele reduz as cotas, mas volta para a conta do
resultado. O valor investido não muda com o come-cotas.

Encerrada a posição, o resultado mostrado é depois do IR e do IOF informados
nos resgates e do come-cotas calculado. O percentual é ponderado no tempo:
veja [evolução](../telas/evolucao.md).

### Subclasses

Quando uma classe se divide, a subclasse herda as cotas da classe anteriores
à sua primeira cota. Assim o histórico não começa no dia da divisão.

## Come-cotas

O fundo aberto antecipa imposto em maio e novembro, cancelando cotas:

- o dia é o da última cota do mês. Ele só é aceito quando já existe cota de um
  mês seguinte, prova de que o mês está completo. Até lá, a página de detalhes
  lista o mês como pendente;
- a base é a alta da cota desde a aplicação ou desde o último come-cotas;
- a alíquota é de 15% (longo prazo) ou 20% (curto prazo);
- com a cota abaixo da última base, nada é cobrado e a base fica onde estava:
  a perda compensa os ganhos seguintes;
- uma aplicação feita no próprio dia do come-cotas não paga.

Não há come-cotas em fundo tratado como de ações, em fundo fechado (todo FIP
é lido como fechado) nem em previdência.

O come-cotas é calculado, não registrado. Aparece no histórico, sem opção de
editar, e muda sozinho se a CVM corrigir uma cota.

## Imposto de renda no resgate

As tabelas ficam em `backend/app/core/taxation.py`, que também serve às
classes de renda fixa.

### Fundos

| Tabela | Alíquota pelo prazo da aplicação |
| --- | --- |
| Longo prazo | 22,5% até 180 dias; 20% até 360; 17,5% até 720; 15% depois |
| Curto prazo | 22,5% até 180 dias; 20% depois |
| Ações | 15%, em qualquer prazo |

A alíquota incide sobre o ganho desde a aplicação, já sem o IOF. Desse imposto
desconta-se o come-cotas já pago pelas cotas resgatadas. O saldo nunca fica
negativo.

A tabela é **do fundo**, não da aplicação, e vale para todos os lotes. O
Cotinga a deduz do cadastro: se a classificação da CVM ou a da ANBIMA começa
por "Ações", a tabela é a de ações. Sem nenhuma das duas, decide o nome do
fundo. Nos demais casos, vale longo prazo. O cadastro nunca leva a curto
prazo, porque o campo de tributação da CVM vem como "N/A" na maioria das
classes.

Quando a dedução erra, o seletor "Tributação" no topo da página de detalhes
troca a tabela, inclusive para curto prazo. A escolha é de cada usuário,
prevalece sobre o cadastro e recalcula toda a posição, come-cotas incluído.
Escolher de novo a opção marcada "cadastro da CVM" desfaz a troca.

### Previdência

A tabela é escolhida em cada aporte e não se troca na página de detalhes.

| Tabela | Alíquota |
| --- | --- |
| Regressiva | 35% até 2 anos do aporte; 30% até 4; 25% até 6; 20% até 8; 15% até 10; 10% depois |
| Progressiva | 15% na fonte; a declaração anual ajusta |

No PGBL, o imposto incide sobre todo o valor resgatado. No VGBL, só sobre o
ganho. Como isso entra na declaração:
[imposto de renda](../telas/imposto-de-renda.md).

### IOF

Vale para fundos de longo e curto prazo, sobre o ganho de resgates nos
primeiros 29 dias. Vai de 96% no primeiro dia a 3% no 29º. Fundos de ações e
previdência não têm IOF no Cotinga.

### Informado e calculado

| Onde | Valor usado |
| --- | --- |
| Posição aberta: IR, IOF e valor líquido | estimativa, como se tudo fosse resgatado pela última cota |
| Resgate registrado | o IR e o IOF salvos na movimentação |
| Come-cotas | sempre calculado |

O formulário de resgate preenche IR e IOF com a estimativa e os atualiza até
o investidor digitar um valor. Vale o que for salvo: campo em branco é zero, e
nenhuma estimativa o substitui depois. Na edição, os valores salvos ficam.

As estimativas usam as cotas públicas da CVM. O extrato da plataforma pode
arredondar cotas e impostos de outro jeito.

## FIP

O FIP não publica cota diária; informa uma a cada quatro meses. Por isso:

- o formulário aceita qualquer data e sugere a cota do último informe, com a
  data dele. A cota da operação pode ser outra;
- a cota do último informe se repete nos dias do CDI e, depois do último CDI
  publicado, nos pregões da B3;
- antes do primeiro informe, vale a cota das próprias movimentações. Ela marca
  a posição, mas nunca é sugerida como se fosse da CVM;
- um FIP com mais de uma classe de cotas no mesmo informe aparece na busca
  como uma série por classe.

## Prazo de resgate

São dois números, ambos contados do pedido: cotização (D+30) e pagamento
(D+32), em dias úteis ou corridos. O pagamento não vem antes da cotização, e
cada um vai até 3.650 dias.

O prazo vem do extrato anual que o fundo entrega à CVM. O prazo informado pelo
usuário prevalece. Ele não entra no cálculo da posição nem do imposto: serve à
tela de [liquidez](../telas/liquidez.md), onde se informa o prazo dos fundos
que não o têm. Pelo [MCP](../mcp.md) também se muda o prazo de um fundo ou se
volta ao da CVM.

## Formulário

Fundo e previdência usam o mesmo formulário, com textos próprios: "Aplicação"
em fundo, "Aporte" em previdência.

- A data abre no último dia de semana ou, na página de detalhes, na última
  cota conhecida. Só aceita pregões da B3 e não passa da última cota da CVM; o
  FIP é a exceção.
- A cota do dia vem da CVM. Sem cota no dia, vale a última da semana anterior;
  sem nenhuma, o formulário pede a do extrato. Uma cota digitada fica até o
  fundo ou a data mudar.
- No resgate, a tela mostra as cotas disponíveis e oferece "Resgatar tudo".
- Com um só lugar possível, ele vem escolhido. Com vários, o investidor
  escolhe entre os que têm cotas.
- Na página de detalhes, um aporte de previdência vai para um dos planos em
  carteira. Para abrir outro plano do mesmo fundo, use o menu de registro.

Para corrigir um resgate total, acione "Resgatar tudo" de novo. O valor
em reais é arredondado em centavos, e convertê-lo em cotas pode deixar uma
sobra ou passar do saldo.

## Página de detalhes

Fica em `/investments/[id]`, como em todas as classes
(`frontend/app/(app)/investments/[instrumentId]`). Mostra:

1. valor bruto, valor investido, resultado e valor líquido. Encerrada a
   posição, total resgatado, valor investido, resultado e impostos retidos;
2. o gráfico das cotas e da posição;
3. as aplicações ou aportes ainda em carteira, cada um com ganho, come-cotas,
   alíquota e faixa, imposto e valor líquido;
4. o histórico de movimentações e come-cotas, com editar e excluir;
5. "Sobre o cálculo", com as regras e os avisos: cotas ainda não importadas,
   resgate maior que o saldo e come-cotas pendente.

O botão de atualizar busca de novo as cotas daquele fundo.

## Onde está no código

| Assunto | Arquivo |
| --- | --- |
| Lotes, come-cotas, resgates e estimativas | `backend/app/funds/ledger.py` |
| Movimentações, posição, tabela e prazo | `backend/app/funds/services.py` |
| Página de detalhes | `backend/app/funds/details.py` |
| Atualização das cotas e repetição do FIP | `backend/app/funds/sync.py` |
| Gravação, edição e versões, comuns às classes | `backend/app/core/asset_movements.py` |
| Rotas e contratos da API | `backend/app/routers/funds.py`, `backend/app/schemas/funds.py` |
| Cadastro e dedução da tabela | `backend/app/sources/cvm_funds.py` |
| Telas | `frontend/components/funds`, `frontend/lib/funds/format.ts` |
| Testes | `backend/tests/funds/test_funds.py` |
