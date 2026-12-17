# Arquitetura

```
navegador ── http://localhost:3000 ── Next.js ── /api/* ── FastAPI ── SQLite (SQLCipher)
                                                             │
assistente ── stdio ── servidor MCP ── o mesmo banco         ├── arquivos públicos em cache
                                                             └── B3, CVM, Tesouro, ANBIMA, BCB, Yahoo
```

- **Frontend** (`frontend/`): Next.js. Desenha as telas e repassa `/api/*` ao
  backend, de modo que o navegador fala com uma origem só e não há CORS.
- **Backend** (`backend/`): um processo FastAPI. Atende a API e, em segundo
  plano, baixa os dados de mercado.
- **Servidor MCP** (`backend/app/mcp_server`): outro processo, iniciado pelo
  assistente, com os mesmos serviços e o mesmo banco
  ([detalhes](mcp.md)).

É um app local de uma pessoa ou família. Por isso há um processo só, sem
fila externa nem cache distribuído, e o limite de login fica em memória.

## Da operação à posição

Só o que a pessoa registrou é fonte de verdade. Cada operação é uma linha de
`movements`, a mesma tabela para todas as classes; posição, custo, resultado
e imposto são recalculados a partir dela.

1. A tela envia a operação com um `submission_id`. Reenviar o mesmo id
   devolve a operação já gravada, sem duplicar.
2. O serviço da classe resolve o ativo (`instruments`) e os valores.
3. O **ledger** da classe refaz a história daquele ativo com a operação
   dentro. Se a conta não fecha (vender mais do que havia no dia, por
   exemplo), nada é gravado.
4. Gravada, a resposta volta na hora e a busca de preços segue em segundo
   plano.

Editar e excluir exigem a `version` que a tela leu: se outra sessão mudou a
operação, a API responde 409. A exclusão é lógica (`deleted_at`) e cada
mudança guarda o antes e o depois em `movement_revisions`.

## Classes de ativo

| Classe | Segmento da API | Pacote | `asset_class` | `market` |
|---|---|---|---|---|
| [Bolsa](classes/bolsa.md) | `listed` | `listed` | `equity` | `B3` |
| [Fundos e previdência](classes/fundos-e-previdencia.md) | `funds` | `funds` | `fund` | `CVM` |
| [Tesouro Direto](classes/tesouro-direto.md) | `government-bonds` | `government_bonds` | `government_bond` | `TESOURO` |
| [Títulos bancários](classes/titulos-bancarios.md) | `bank-securities` | `bank_securities` | `private_credit` | `BANCO` |
| [Crédito privado](classes/credito-privado.md) | `corporate-debt` | `corporate_debt` | `corporate_bond`, `securitized_credit` | `SND`, `CETIP` |

Cada pacote tem `ledger.py` (as contas), `services.py` (registrar, corrigir,
posição), `details.py` (a página do investimento) e, quando busca preços,
`sync.py`. As quatro últimas classes compartilham o esqueleto
`core/asset_movements.py`: posse, criação idempotente, versão e revisão. A
bolsa tem o seu, porque um lote pode ficar negativo e os eventos corporativos
mudam a quantidade.

Todas usam a mesma página no frontend, `/investments/[id]`: a API diz a
classe e a tela monta os detalhes dela.

## Camadas do backend

Um pacote só importa dos que estão abaixo. `uv run lint-imports` confere, e
a CI roda.

| Camada | O que faz |
|---|---|
| `main` | Monta o app |
| `routers`, `jobs`, `mcp_server` | As portas: HTTP, segundo plano e MCP |
| `dependencies` | Sessão, CSRF e origem de cada requisição |
| `runtime` | O que vive com o processo: banco, fontes, fila |
| `reports`, `brokerage_notes` | Relatórios da carteira e importação de notas |
| `investments` | O que reúne as classes: posições, evolução, estado |
| `listed`, `funds`, `government_bonds`, `bank_securities`, `corporate_debt` | Uma classe cada; nenhuma importa outra |
| `core` | Contas, portfólios, tabelas de imposto, rentabilidade |
| `market` | Preços, eventos, índices, calendário e a fila |
| `sources` | Um cliente por fonte pública; não conhece a carteira |
| `schemas`, `models`, `database`, `config`... | A base |

## Segundo plano

Os trabalhos esperam a primeira tela ser servida (ou 30 segundos) para não
atrasar a abertura do app. Depois, correm em paralelo:

| Trabalho (`jobs.py`) | O que faz |
|---|---|
| `refresh_market_data` | Uma rodada por dia, depois do fechamento; a cada 15 minutos, tenta de novo o que a fonte ainda não publicou |
| `official_documents` | Lê um por vez os documentos oficiais do que está na carteira |
| `warm_up` | Baixa os anos de cotações da B3 |
| `external_syncs` | A cada 10 segundos, põe na fila o que o servidor MCP registrou |
| `check_updates` | A cada seis horas, pergunta ao GitHub a última versão |

As buscas de preço passam por uma fila única, um ativo por vez: primeiro o
que está na carteira, depois o que já foi vendido. Trechos que ocupam o
processador também se revezam (`background.cpu_lane`), para que no máximo um
concorra com as telas. Veja [Dados de mercado](dados-de-mercado.md).

## Escolhas que atravessam o código

- **`Decimal` do início ao fim.** Valores são gravados como texto, porque o
  `NUMERIC` do SQLite os converteria em ponto flutuante. Os ledgers calculam
  com 60 dígitos e a resposta corta em 12 casas.
- **Instantes em UTC.** O SQLite não guarda fuso; um horário sem fuso é
  recusado na gravação.
- **A pessoa prevalece sobre o cadastro.** Prazo de resgate e tabela de IR
  de um fundo, IR e IOF do extrato e o valor de um provento informados por
  ela valem mais que os calculados.
- **Vender a descoberto é explícito.** Sem `short_sale`, a API recusa a
  venda e informa quanto há disponível.
- **Dado que falta é dito.** Um cálculo sem preço ou sem documento traz a
  limitação na resposta, em vez de um número plausível.
- **Dados públicos de anos fechados vêm em [pacotes](pacotes-de-dados.md)**,
  para uma instalação nova não começar baixando décadas.
- **Português para quem usa, inglês no código.** Mensagens da API já saem
  prontas para a tela.

## Acrescentar

### Uma classe de ativo

1. Pacote em `backend/app` com ledger, serviços, detalhes e sincronização,
   sobre `AssetClass`; um `market` e os tipos de movimento em `models.py`.
2. Schemas, router (em `routers/__init__.py`) e a migração.
3. As junções: `investments/movements.py` (`SEGMENTS`),
   `investments/positions.py`, `investments/evolution.py`,
   `investments/sync.py`, os relatórios de `reports/` e o servidor MCP.
4. O pacote na lista de camadas de `backend/pyproject.toml`.
5. No frontend, `components/<classe>/` com o seletor, o formulário e os
   detalhes, e a classe em `lib/asset-routes.ts`.
6. Testes e uma página em `docs/classes`.

### Uma fonte de dados

1. Um módulo em `backend/app/sources`, que só baixa, lê e guarda em cache.
2. A instância em `runtime.py` e, se for diária, a etapa em
   `jobs.daily_sources`, com um nome que a tela possa mostrar.
3. O que fazer quando o arquivo falha ou vem vazio: manter o que já havia.
4. Testes com um arquivo inventado no formato da fonte, e a linha em
   [Dados de mercado](dados-de-mercado.md).

### Uma tela

1. A rota em `frontend/app/(app)` e os componentes em `components/`.
2. A entrada no menu, em `components/shell/app-sidebar.tsx`.
3. Os padrões de [Interface](interface.md) e uma página em `docs/telas` que
   cite a rota.
