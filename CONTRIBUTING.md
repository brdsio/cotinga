# Como contribuir

## Preparar

1. Suba o app seguindo [Desenvolver](#desenvolver).
2. Leia o [`AGENTS.md`](AGENTS.md) da raiz e o da parte que vai mudar. As
   regras valem para pessoas e agentes.
3. Instale os hooks: `uvx pre-commit install`. Eles formatam o que você
   commita.

## Desenvolver

Precisa do [uv](https://docs.astral.sh/uv/) e do Node.js (a CI e as
imagens usam a versão 24). O uv instala o Python e o `sqlcipher3`, que traz
o SQLCipher.

```sh
cd backend
uv sync
uv run python -m app.sources.data_packages install
cd ../frontend
npm install
npm run dev
```

O comando `install` prepara a [cópia inicial dos dados de mercado](docs/pacotes-de-dados.md).

Abra `http://localhost:3000` e crie a sua conta. O comando sobe o Next.js
na porta 3000 e o FastAPI na 8000; `Ctrl+C` encerra os dois.

## Fluxo

- Trabalhe numa branch e abra um pull request contra `main`.
- Um pull request faz uma coisa. Separe refatoração de mudança de
  comportamento em commits diferentes.
- Atualize no mesmo commit a página de [`docs/`](README.md#documentação) que
  descreve o que você mudou.

| Mudou | Faça também |
|---|---|
| `backend/app/schemas/` ou uma rota | `npm run api:types` em `frontend/`, e versione `frontend/lib/api-types.gen.ts` |
| Um modelo do banco | Uma [migração](docs/operacao.md#migrações) |
| Um arquivo de lugar, ou uma tela nova | `python scripts/check_docs.py` |
| Pacotes de dados de mercado | Registre a origem em [Pacotes de dados](docs/pacotes-de-dados.md) e atualize o manifesto |

## Verificar

```sh
cd backend
uv run ruff format --check
uv run ruff check
uv run lint-imports
uv run pytest

cd ../frontend
npm run lint
npm run typecheck
npm test
npm run build

cd ..
python scripts/check_docs.py
```

A CI roda tudo isso, confere que os tipos da API estão em dia e monta as
imagens Docker.

## Commits

Em português, no imperativo, dizendo o que muda para quem usa ou mantém o
sistema. O corpo explica o porquê e o que foi descartado.

```
Não mostra títulos bancários como na fila de atualização

CDB, LCA e afins são marcados na curva e nunca entram na fila; sem registro
de sincronização, apareciam como pendentes para sempre.
```

## Testes

- Falam a língua do negócio ("cobrir uma venda a descoberto abre posição
  comprada") e usam só dados inventados e bancos temporários.
- Espelham o código: `backend/tests/<pacote>/` e
  `frontend/tests/<domínio>/`.
- As fábricas de notas, cotações e documentos estão na raiz de
  `backend/tests`; as do frontend, em `frontend/tests/support`.
- Telas se verificam no navegador: diga no pull request se você olhou.
