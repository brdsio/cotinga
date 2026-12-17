# Regras do repositório

O Cotinga é um app local de investimentos pessoais: FastAPI e SQLite
criptografado em [`backend/`](backend/README.md), Next.js em
[`frontend/`](frontend/README.md). Estas regras valem para pessoas e
agentes, nos dois lados. Leia também as da parte que vai mudar:
[backend](backend/AGENTS.md) ou [frontend](frontend/AGENTS.md).

## Antes de mudar

- Entenda o desenho em [Arquitetura](docs/arquitetura.md). Ela traz também
  os passos para [acrescentar](docs/arquitetura.md#acrescentar) uma classe de
  ativo, uma fonte ou uma tela.
- Leia a página da tela em `docs/telas` ou da classe em `docs/classes`: é lá
  que está o que ela deve fazer.
- Uma mudança que contrarie uma das
  [escolhas que atravessam o código](docs/arquitetura.md#escolhas-que-atravessam-o-código)
  começa por uma conversa.

## Dados reais

- Notas de corretagem, extratos, documentos e valores da carteira de uma
  pessoa nunca entram em teste, fixture, documentação ou commit. Leia-os só
  na máquina, para entender o formato; os testes usam dados inventados.
- `backend/data/` guarda o banco de quem usa o app nesta máquina, e
  `backend/.env`, a configuração. Os dois ficam fora do git. Não altere o
  banco para testar: os testes criam um temporário.

## Idioma

- Português do Brasil em tudo o que se lê: interface, mensagens da API,
  documentação (com os nomes dos arquivos de `docs/`) e commits.
- Inglês no código: nomes, comentários, rotas, parâmetros e colunas
  (`/register`, não `/cadastro`).

## Na mesma mudança

- Corrigiu um erro? Inclua um teste que falhe sem a correção.
- Mudou o comportamento? Atualize a página de `docs/` que o descreve, no
  mesmo commit. Cada regra fica num lugar só; nos outros, um link.
- Mudou um schema ou uma rota da API? Gere os tipos com `npm run api:types`,
  em `frontend/`.
- Mudou uma operação ou um relatório? Veja se o
  [servidor MCP](docs/mcp.md) precisa acompanhar: ele usa os mesmos serviços.
- Criou uma tela, ou moveu um arquivo? Rode `python scripts/check_docs.py`,
  que confere links, caminhos e rotas citados.

## Entregar

- Rode a [verificação](CONTRIBUTING.md#verificar) da parte que mudou. Diga o
  que rodou, o que falhou e o que não conferiu.
- Branch, pull request e mensagem de commit seguem o
  [CONTRIBUTING](CONTRIBUTING.md#fluxo).
