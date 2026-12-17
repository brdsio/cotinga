# Frontend

As telas do Cotinga: Next.js (App Router), React, TypeScript e Tailwind. O
servidor do Next busca os dados no backend e entrega a página pronta; o
navegador só fala com o Next, que repassa `/api/*` ao backend.

As contas financeiras ficam no backend. Aqui se formata, soma linhas de
tabela e recorta séries já calculadas.

Este Next tem mudanças em relação a versões conhecidas. Antes de usar uma
API dele, leia o guia em `node_modules/next/dist/docs/`. As regras para quem
altera o código estão em [AGENTS.md](AGENTS.md).

## Rodar

É preciso o Node 24, a versão da CI e da imagem Docker, e o `uv`, que roda
o backend.

```bash
npm install
npm run dev
```

`npm run dev` sobe o backend na porta 8000 e o Next na 3000, só em
`127.0.0.1`. Se um dos dois cai, o outro é encerrado. No Windows, um vigia
(`scripts/dev-reaper.mjs`) fecha os dois se o terminal for fechado à força,
para não deixar portas ocupadas.

Aceita opções do Next: `npm run dev -- --port 3001`. Em outra porta, inclua a
origem em `COTINGA_ALLOWED_ORIGINS`, no backend; sem isso, o login e toda
gravação são recusados.

| Script | O que faz |
| --- | --- |
| `npm run dev` | Backend e frontend juntos |
| `npm run dev:frontend`, `npm run dev:backend` | Um de cada vez |
| `npm run build`, `npm start` | Compila e serve em produção |
| `npm run lint` | ESLint, com as regras do Next |
| `npm run typecheck` | TypeScript, sem gerar arquivos |
| `npm test` | Testes |
| `npm run format` | Prettier, que também ordena as classes do Tailwind |
| `npm run api:types` | Gera os tipos da API a partir do backend |

A CI roda lint, typecheck, test e build, e confere que os tipos da API estão
em dia.

## Organização

| Pasta | O que tem |
| --- | --- |
| `app/(app)/` | Páginas com sessão, dentro do menu e do cabeçalho |
| `app/(auth)/` | `/login` e `/register`, sem menu |
| `components/ui/` | Peças básicas (botão, tabela, diálogo), no estilo shadcn sobre Base UI |
| `components/shared/` | O que várias telas usam: números, datas, cabeçalho, campos |
| `components/shell/` | Menu, cabeçalho, tema, valores ocultos, aviso de versão |
| `components/account/` | Entrar, cadastrar, configurações, portfólios, plataformas |
| `components/investments/` | Carteira, encerrados, histórico e gráficos de um investimento |
| `components/reports/` | Evolução, alocação, liquidez, garantias e imposto |
| `components/listed/`, `components/funds/` | Bolsa; fundos e previdência |
| `components/government-bonds/`, `components/bank-securities/`, `components/corporate-debt/` | Tesouro Direto; títulos bancários; crédito privado |
| `hooks/` | Estado que os componentes dividem |
| `lib/` | Funções sem tela, em pastas com os mesmos nomes |
| `tests/` | Testes, idem |

O atalho `@/` aponta para a raiz do frontend.

### Páginas

Uma `page.tsx` é um componente de servidor curto: lê o endereço, busca os
dados em paralelo e os passa a uma view de `components/`. A view é de
cliente e cuida da interação. Parâmetro inválido do endereço é ignorado e
vale o padrão; só a página de um investimento responde "não encontrado".

Todo investimento abre em `/investments/[id]`, qualquer que seja a classe. A
página pergunta à API qual é (`/api/investments/{id}`) e carrega a view da
classe. A correspondência entre classe e segmento da API está em
`lib/asset-routes.ts`.

`/investments?register=...` abre um formulário de operação já preenchido
(`lib/investments/register-link.ts`), sem gravar nada. `/llms.txt` descreve
esses endereços a um agente; o texto é de
`lib/investments/agent-guide.ts`.

### Navegação

As páginas dizem ao menu e ao cabeçalho onde estão pelo contexto de
`components/shell/investment-navigation.tsx`: o portfólio visto, o seletor
do cabeçalho e as etapas do caminho. Uma tela com seletor precisa publicá-lo
(`setWallet`) e ter a rota na lista de `components/shell/site-header.tsx`.

### Hooks

| Hook | Para quê |
| --- | --- |
| `hooks/use-movement-form.ts` | Portfólio, plataforma, validação e gravação de uma operação |
| `hooks/use-debounced-lookup.ts` | Consulta enquanto se digita: espera e cancela a anterior |
| `hooks/use-prefilled-pick.ts` | Escolhe o ativo que o endereço nomeia |
| `hooks/use-view-param.ts` | Aba aberta, guardada no endereço |
| `hooks/use-chosen-portfolio.ts` | Portfólio escolhido no endereço, ou nenhum |
| `hooks/use-mobile.ts` | Se a tela tem menos de 768 px |
| `hooks/use-mounted.ts` | Se a página já está no navegador (o tema salvo só existe lá) |

## Chamadas à API

Há dois caminhos, conforme onde o código roda.

| | No servidor | No navegador |
| --- | --- | --- |
| Arquivo | `lib/api.ts` | `lib/client.ts` |
| Quem usa | `page.tsx` e `layout.tsx` | Componentes de cliente |
| Endereço | Direto no backend | `/api/...`, no próprio Next |
| Cookies | Repassados do pedido | Os do navegador |
| Sem sessão (401) | Redireciona para `/login` | Devolve o erro a quem chamou |

Nenhum dos dois guarda cache.

Em `lib/client.ts` há duas funções:

- `api()` devolve o corpo ou lança `ApiError`, com a mensagem do servidor.
- `apiResult()` devolve `{ ok, status, body }` sem lançar por erro HTTP,
  para quem precisa ler a recusa. Falha de rede ainda lança.

Componente de cliente não chama `fetch` direto: é `lib/client.ts` que põe o
token CSRF nas gravações.

### Proxy

`next.config.ts` repassa `/api/*` ao endereço de `COTINGA_API_URL` (padrão
`http://127.0.0.1:8000`). O Next grava esse endereço no build: mudá-lo exige
compilar de novo. `lib/api.ts` lê a mesma variável ao rodar. O limite do
proxy é de cinco minutos, porque a prévia de uma nota de corretagem pode
esperar dados históricos da B3.

O mesmo arquivo põe os cabeçalhos de segurança, que impedem, entre outras
coisas, abrir o app dentro de outra página.

### Tipos

Nenhum tipo de resposta é escrito à mão. `npm run api:types` exporta o
OpenAPI do backend, gera `lib/api-types.gen.ts` e apaga o arquivo
intermediário. Não precisa do backend no ar, só do `uv`. Rode-o sempre que
mudar um schema ou uma rota, e versione o resultado.

`lib/api-schema.ts` dá o atalho `Schema["PositionResponse"]`, e `lib/api.ts`
nomeia os tipos que as telas usam. Os vocabulários (classe, situação) chegam
como uniões de literais, e o valor que o backend acrescenta passa a existir
aqui ao gerar os tipos.

### Sessão

O login grava dois cookies:

| Cookie | Lido pelo JavaScript | Para quê |
| --- | --- | --- |
| `cotinga_session` | Não | Identifica a sessão |
| `cotinga_csrf` | Sim | Volta no cabeçalho `X-CSRF-Token` em cada gravação |

O backend recusa a gravação sem o token, vinda de origem não autorizada ou
que não seja JSON. Entrar e cadastrar ainda não têm token e passam só pelas
duas últimas conferências. As regras de login estão em
[Conta e navegação](../docs/telas/conta-e-navegacao.md#entrar-e-sair).

### Depois de gravar

Dois eventos na janela avisam o resto da tela, já que os diálogos não mudam
o endereço:

- `cotinga:movements`: o menu confere que itens mostrar
  (`lib/investments/movements-events.ts`).
- `cotinga:market-data`: as linhas de atualização consultam a fila na hora.
  Títulos bancários e cupons do Tesouro não o disparam.

`hooks/use-movement-form.ts` dispara os dois. Cada operação nova leva um
`submission_id`, que torna seguro repetir o envio; cada edição leva a
`version` que foi lida.

## Aparência

Os tokens ficam em `app/globals.css`. Antes de criar um componente, veja em
[Interface](../docs/interface.md) se o padrão já existe. As classes se
juntam com `cn`, do pacote de mesmo nome, reexportado por `lib/utils.ts`.

Quantias passam por `components/shared/figure.tsx` ou `useMoney()`; sem
isso, o botão de ocultar valores não as alcança.

## Testes

`npm test` usa o executor do próprio Node, sem navegador nem backend. Para
um arquivo só: `node --test tests/reports/benchmarks.test.mjs`.

- As funções de `lib/` são importadas direto.
- Os componentes são renderizados em HTML estático e conferidos pelo texto.
  Importe `tests/support/tsx-loader.mjs` antes: ele compila TSX e resolve
  `@/`.
- `tests/support/money-markup.mjs` desfaz a marcação das quantias, para
  comparar com "R$ 1.234,56".
- `tests/support/investment-fixtures.mjs` tem dados sintéticos. Nunca use
  dados reais.

Cliques, foco e efeitos não são cobertos: confira-os no navegador.

## Docker

O `Dockerfile` compila em modo standalone (`COTINGA_STANDALONE=1`), que leva
para a imagem só os pacotes usados, e roda como o usuário `node`, sem
privilégios de root. Como subir tudo está em
[Operação](../docs/operacao.md#docker).
