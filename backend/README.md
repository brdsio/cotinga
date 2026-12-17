# Backend

API em FastAPI com SQLModel e SQLite criptografado por SQLCipher. As camadas,
o ciclo de uma operação e os trabalhos de segundo plano estão em
[Arquitetura](../docs/arquitetura.md); as variáveis, em
[Operação](../docs/operacao.md).

```sh
uv sync
uv run python -m app.sources.data_packages install
uv run uvicorn app.main:create_app --factory --reload --reload-dir app
```

No dia a dia, `npm run dev` em `frontend/` sobe os dois lados.

## Pastas

| Pasta | O que tem |
|---|---|
| `app/` | O código, um pacote por domínio |
| `alembic/versions/` | As migrações, aplicadas ao subir |
| `public_data/` | [Pacotes de dados instalados localmente](../docs/pacotes-de-dados.md) |
| `data/` | O banco e o cache desta máquina; fora do git |
| `scripts/` | `export_openapi.py`, usado por `npm run api:types` |
| `tests/` | Espelham `app/` |

## Como uma rota é feita

- O router valida a entrada, chama um serviço e traduz os erros. Regra de
  negócio fica no serviço ou no ledger.
- Leitura pede `Authenticated`. Gravação pede também `CsrfProtected` e
  `TrustedOrigin` (`dependencies.py`).
- Todo serviço recebe o `user_id` da sessão e filtra por ele.
- Erros do domínio viram HTTP em `routers/common.py`: não encontrado é 404,
  conflito de versão é 409 e valor inválido é 422, com a mensagem em
  português que a tela mostra.
- A resposta é um modelo de `schemas/`; dele saem os tipos do frontend.

`request_guard.py` limita o corpo a 256 KB (62 MB nas notas de corretagem),
põe os cabeçalhos de segurança e registra as requisições lentas.

## Banco

- `database.py` abre cada conexão com a chave, as chaves estrangeiras e o
  modo WAL.
- `models.py` tem todas as tabelas. As principais:

| Tabela | Guarda |
|---|---|
| `movements`, `movement_revisions` | As operações e suas mudanças |
| `instruments` | Cada ativo, por mercado e código |
| `daily_prices`, `current_quotes` | Fechamentos e a cotação do momento |
| `corporate_actions`, `corporate_action_credits` | Eventos e o que cada conta recebeu |
| `source_documents`, `corporate_action_evidence` | Os documentos que sustentam um evento |
| `market_data_syncs`, `market_rounds` | O estado das atualizações |
| `portfolios`, `institutions`, `investment_accounts` | A organização da pessoa |

## Testes

```sh
uv run pytest
uv run pytest tests/funds -k come_cotas
```

Cada teste cria um banco temporário, e a rede não é usada: as fontes recebem
arquivos inventados.
