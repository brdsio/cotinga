# Conta e navegação

Tudo o que envolve as telas de investimento: entrar e cadastrar, o menu, o
cabeçalho com o seletor de portfólio, as telas de portfólios e de
plataformas, as configurações da conta e o aviso de versão nova.

| Rota | Tela |
| --- | --- |
| `/` | Redireciona para `/investments` |
| `/login` | Entrar |
| `/register` | Criar conta |
| `/portfolios` | Portfólios |
| `/investment-platforms` | Plataformas de investimento |
| `/settings` | Configurações: perfil, senha e tema |

Toda tela fora de `/login` e `/register` exige sessão: sem ela, ou com ela
vencida, o servidor do frontend redireciona para `/login`.

## Primeiro acesso

Em `/register` informam-se nome (2 a 120 caracteres), e-mail e senha (8 a
128). O cadastro cria de uma vez, numa só transação:

- o usuário, com o e-mail em minúsculas;
- o portfólio "Pessoal";
- uma plataforma em reais para cada instituição do
  [catálogo](#catálogo-e-instituições-próprias), a começar por BTG Pactual e
  XP;
- a sessão, já aberta.

Em seguida abre `/investments` com a carteira vazia e um só botão,
"Registrar operação". O menu começa curto e cresce com o que se registra
(veja [Menu](#menu)). O passo a passo de uso está em
[Primeiros passos](../uso.md).

Por padrão, o cadastro fecha depois da primeira conta: a segunda tentativa
recebe uma mensagem que explica como reabri-lo com
`COTINGA_OPEN_REGISTRATION=true`. Com mais de uma conta, cada uma só vê os
próprios portfólios, plataformas e operações.

## Entrar e sair

- E-mail ou senha errados dão a mesma mensagem, sem dizer qual. O servidor
  confere um hash mesmo quando o e-mail não existe.
- Dez falhas em 15 minutos para o mesmo e-mail, ou trinta para o mesmo
  endereço de rede, bloqueiam o login até a janela passar. Enquanto
  bloqueado, nem a senha certa entra. Um login bem-sucedido zera só a
  contagem do e-mail. A contagem fica na memória do backend.
- A sessão dura 30 dias desde o login e não se renova com o uso.
- "Sair", no menu da conta, revoga a sessão no servidor e apaga os
  cookies. Se falhar, o aviso aparece acima do menu da conta.

Como a sessão e o CSRF funcionam nas chamadas está no
[README do frontend](../../frontend/README.md#sessão).

## Menu

O menu lateral só mostra o que tem conteúdo. As condições vêm do servidor
junto com a página, para ele não crescer depois de carregado, e são
conferidas de novo a cada navegação e a cada operação registrada, editada
ou excluída.

| Grupo | Item | Rota | Aparece quando |
| --- | --- | --- | --- |
| Carteira | [Investimentos](investimentos.md) | `/investments` | Sempre |
| | Em carteira e Encerrados | `/investments` e `/investments/closed` | Alguma posição foi encerrada |
| | [Evolução](evolucao.md) | `/evolution` | Já houve alguma operação |
| | [Alocação](alocacao.md) | `/allocation` | Já houve alguma operação |
| | [Liquidez](liquidez.md) | `/liquidity` | Já houve alguma operação |
| | [Garantias](garantias.md) | `/guarantees` | Já houve título bancário, debênture, CRI ou CRA |
| Impostos | [Imposto de renda](imposto-de-renda.md) | `/taxes/annual` | Já houve alguma operação |
| | DARF e Declaração | `/taxes` e `/taxes/annual` | Já houve operação na bolsa |
| Gerenciar | Portfólios | `/portfolios` | Sempre |
| | Plataformas | `/investment-platforms` | Sempre |

- "Já houve" conta também as operações excluídas: o item não some quando a
  última delas é apagada.
- Os subitens só existem aos pares. Sem operação na bolsa, "Imposto de
  renda" leva direto à declaração, porque não há DARF a apurar.
- A página de um investimento (`/investments/[id]`) marca "Em carteira" ou
  "Encerrados", conforme a situação dele; a importação de notas
  (`/investments/import`) marca "Em carteira".

O menu recolhe para uma faixa de ícones, cada um com o nome numa dica, pelo
botão do cabeçalho, pela borda do menu ou por Ctrl+B (Cmd+B no Mac). Em
telas com menos de 768 px ele vira um painel que abre por cima. Recarregar
a página o traz aberto de novo.

No rodapé, o menu da conta leva a `/settings`, troca o tema e sai.

## Cabeçalho

A barra do topo tem o botão do menu, o caminho de navegação e o olho que
oculta valores. O caminho diz onde se está e leva de volta: "Cotinga >
Investimentos > Todos > Encerrados > PETR4", por exemplo. Os links mantêm o
portfólio e a ordem da tabela.

### Seletor de portfólio

Com dois ou mais portfólios, o nome do que se vê no caminho vira uma lista:

| Telas | Opções | Sem escolha |
| --- | --- | --- |
| Investimentos, Encerrados, Evolução, Alocação, Liquidez | "Todos" e cada portfólio | "Todos" |
| Garantias, DARF, Declaração | Só cada portfólio | O primeiro |

Garantias e imposto não têm "Todos" porque ali cada portfólio é um CPF. As
telas de imposto têm ainda o seletor de ano, presente mesmo com um só
portfólio.

A escolha fica no endereço (`?portfolio_id=`), e os links do menu a levam
de uma tela a outra. O portfólio que Garantias ou Imposto mostram por falta
de escolha não conta: sair dali volta a "Todos". Entre DARF e Declaração, o
ano também acompanha.

### Ocultar valores

O olho troca as quantias por "R$ ••••" em todas as telas. Percentuais e
quantidades continuam visíveis: dizem como a carteira foi, não o tamanho
dela. A escolha vale por navegador e fica guardada por um ano num cookie,
para que a página já chegue do servidor com os valores ocultos. Nos
gráficos, o eixo em dinheiro perde os números.

## Portfólios

`/portfolios` lista, cria e renomeia. Um portfólio é um agrupamento com o
significado que se quiser. Só nas telas de imposto e de garantias ele vale
como um CPF.

- O nome tem de 1 a 120 caracteres; espaços repetidos viram um.
- Dois portfólios não têm o mesmo nome. A comparação ignora maiúsculas,
  acentos e pontuação: "Ações" e "acoes" são iguais.
- Renomear não mexe no histórico. Não há como excluir um portfólio.

## Plataformas

`/investment-platforms` lista as contas em bancos e corretoras. Cada uma tem
instituição, apelido opcional, CNPJ e moeda padrão (BRL, USD ou EUR). Pode
haver várias na mesma instituição; o apelido as distingue. Não há como
excluir uma. Os formulários de operação só oferecem as de moeda BRL.

### Catálogo e instituições próprias

Ao digitar o nome, o campo sugere as instituições do catálogo, 33 bancos e
corretoras gravados pelas migrações, e as que o usuário já criou. No envio, o
backend decide pelo nome:

1. Se ele é o de uma instituição visível, ou um apelido dela, usa essa
   ("NuInvest" e "Easynvest" viram Nubank). A comparação ignora maiúsculas,
   acentos e pontuação.
2. Se não, cria uma instituição própria do usuário, que só ele vê.

Uma instituição própria toma o lugar da do catálogo com o mesmo nome ou CNPJ.

### CNPJ

É o CNPJ impresso na nota de corretagem, e é por ele que a
[importação de notas](operacoes.md) reconhece a corretora.

- Nas instituições do catálogo ele é fixo. Algumas não têm: Clear e Rico
  são marcas da XP, e o CNPJ delas é o da XP; o da corretora do Safra não
  se distinguiu do da gestora.
- Nas próprias ele é opcional. Passa pelos dígitos verificadores e não pode
  ser o de outra instituição visível.

### Limites da edição

"Editar plataforma" troca a instituição da conta; não renomeia a
instituição. Por isso:

- um nome novo cria outra instituição própria, e a anterior continua entre
  as sugestões;
- se a anterior tem CNPJ, o formulário o mantém preenchido, e a troca é
  recusada: é preciso apagá-lo antes;
- passar a conta para uma instituição do catálogo que tem CNPJ só é aceito
  se o CNPJ digitado for o dela.

Portfólios e plataformas também podem ser criados de dentro de um
formulário de operação, pelo "Adicionar" no fim da lista do campo. Ali só se
informa o nome, e a moeda é BRL.

## Configurações

`/settings` tem três abas, guardadas no endereço (`?view=security`,
`?view=preferences`; sem nada, o perfil).

| Aba | O que faz |
| --- | --- |
| Perfil | Muda nome e e-mail. O e-mail não pode ser o de outra conta. Não pede a senha |
| Segurança | Muda a senha. Exige a atual e a confirmação da nova, de 8 a 128 caracteres |
| Preferências | Tema claro, escuro ou do sistema, guardado no navegador |

Trocar a senha encerra todas as outras sessões do usuário e mantém a atual.
O tema inicial é o claro. Não há recuperação de senha nem exclusão da conta.

## Aviso de versão nova

Quando há uma versão mais nova do Cotinga, o menu mostra "Nova versão: X"
acima da conta. O diálogo diz a versão em uso, a nova e a data dela, traz os
comandos para atualizar, que mudam se o app roda em Docker, e um link para
as notas da versão. Nada é atualizado sozinho.

- Quem consulta o GitHub é o backend, ao subir e a cada seis horas, nunca o
  navegador. `COTINGA_UPDATE_CHECK=false` desliga.
- Só contam versões finais (`v0.2.0`). Rascunhos e prévias são ignorados.
- Sem rede ou sem resposta, não há aviso, e a última resposta boa continua
  valendo.
- O aviso vem com a página: aparece ao recarregar, não no meio do uso.

## Onde está no código

| Assunto | Frontend | Backend |
| --- | --- | --- |
| Entrar e cadastrar | `account/auth-form.tsx` | `routers/auth.py`, `core/auth.py` |
| Limite de tentativas | | `request_guard.py`, `runtime.py` |
| Configurações | `account/account-settings.tsx` | `routers/auth.py` |
| Menu | `shell/app-sidebar.tsx` | `routers/portfolio.py` |
| Cabeçalho e seletor | `shell/site-header.tsx`, `shell/investment-navigation.tsx` | |
| Ocultar valores | `shell/hidden-values.tsx` | |
| Portfólios | `account/portfolio-manager.tsx` | `core/portfolio.py` |
| Plataformas | `account/investment-platform-manager.tsx` | `core/portfolio.py`, `core/catalog.py` |
| Versão nova | `shell/update-notice.tsx` | `routers/version.py`, `sources/github_releases.py` |
