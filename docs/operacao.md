# Operação

## Onde ficam os dados

Na execução local, tudo o que é seu está em `backend/data/`, fora do git:

| O quê | O que é |
|---|---|
| `cotinga.db` (e `-wal`, `-shm`) | O banco, criptografado com SQLCipher |
| As pastas ao lado | Cópias de arquivos públicos (B3, CVM, Tesouro...); podem ser apagadas e voltam a ser baixadas |

No Docker, o banco e os arquivos públicos ficam no volume `cotinga_data` e a
chave em `cotinga_key`, para que um backup do banco não leve a chave junto.

## A chave do banco

A chave (32 bytes, 64 caracteres hexadecimais) é criada com o banco. O
backend a procura nesta ordem:

1. `COTINGA_DATABASE_KEY`, no ambiente ou em `backend/.env`;
2. o arquivo indicado por `COTINGA_DATABASE_KEY_FILE` (é o que o Docker usa);
3. o cofre de credenciais do sistema (Credential Manager, Keychain, Secret
   Service), com uma entrada por caminho de banco.

Se o banco existe e a chave não é encontrada, o backend se recusa a subir em
vez de criar outra. Como a entrada do cofre leva o caminho do arquivo,
**mover a pasta do projeto também exige importar a chave de novo**.

```sh
cd backend
uv run python -m app.database_key status
uv run python -m app.database_key export          # imprime a chave
uv run python -m app.database_key import <chave>
```

No Docker:

```sh
docker compose exec backend python -m app.database_key export
docker compose run --rm backend python -m app.database_key import <chave>
```

Guarde a chave num gerenciador de senhas. Sem ela, nada recupera o banco.

## Backup e restauração

1. Pare o app. Com ele rodando, parte dos dados pode estar só no `-wal`.
2. Copie `backend/data/cotinga.db` e, se existir, o `cotinga.db-wal`.
3. Guarde a chave em outro lugar.

Para restaurar, ponha os arquivos no lugar, importe a chave e suba o app.

## Variáveis

No ambiente ou em `backend/.env`; o ambiente prevalece.

| Variável | Padrão | Para quê |
|---|---|---|
| `COTINGA_DATABASE_PATH` | `./data/cotinga.db` | O banco; um caminho relativo parte de `backend/`. Os arquivos públicos ficam na mesma pasta |
| `COTINGA_DATABASE_KEY` | nenhum | A chave; prevalece sobre o arquivo e o cofre |
| `COTINGA_DATABASE_KEY_FILE` | nenhum | Arquivo com a chave, no lugar do cofre |
| `COTINGA_ALLOWED_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Origens aceitas no login e em toda gravação |
| `COTINGA_COOKIE_SECURE` | `auto` | Cookie só por HTTPS; `auto` segue o protocolo da requisição |
| `COTINGA_OPEN_REGISTRATION` | `false` | Aceita novas contas depois da primeira |
| `COTINGA_MARKET_DATA_SYNC` | `true` | Baixa dados de mercado; desligado, só usa o que já tem |
| `COTINGA_UPDATE_CHECK` | `true` | Pergunta ao GitHub, a cada seis horas, se há versão nova |
| `COTINGA_MCP_EMAIL` | nenhum | A conta do [servidor MCP](mcp.md), quando há mais de uma |
| `COTINGA_API_URL` | `http://127.0.0.1:8000` | No frontend: o endereço do backend. Entra no build |

No Compose: `COTINGA_PORT` muda a porta (3000) e `COTINGA_VERSION` escolhe
as imagens publicadas em vez de montar a partir do código.

## Docker

- **Atualizar**: `git pull` e `docker compose up --build -d`. Com imagens
  publicadas, `COTINGA_VERSION=0.2.0 docker compose up -d`.
- **Parar**: `docker compose down`. Com `-v`, apaga o banco e a chave.
- **Rede**: a porta só abre para a própria máquina. Para acessar de fora,
  ponha um proxy com HTTPS na frente e ajuste `COTINGA_ALLOWED_ORIGINS` no
  `compose.yaml`.

## Migrações

O backend aplica as migrações do Alembic ao subir, numa transação, e confere
as chaves estrangeiras antes de gravar. O servidor MCP faz o mesmo ao abrir.

Mudou um modelo em `backend/app/models.py`? Crie a revisão em
`backend/alembic/versions`, com o próximo número:

```sh
cd backend
uv run alembic revision --autogenerate --rev-id 0012_assunto -m "O que muda"
```

Revise o que foi gerado e dê ao arquivo o nome da revisão
(`0012_assunto`), como os outros. `backend/tests/test_migration.py` falha se os
modelos e as migrações divergirem. O catálogo de plataformas também é
alterado por migração, nunca editando a inicial.

## Publicar uma versão

1. Ponha o mesmo número em `backend/pyproject.toml` e
   `frontend/package.json`.
2. Publique no GitHub uma release com a tag `vX.Y.Z`.

O workflow confere os três números e publica as imagens `amd64` e `arm64` no
GitHub Container Registry. Quem usa o app vê o aviso no menu; versões
prévias (`-rc.1`) não geram aviso.

## Quando algo não vai bem

| Sintoma | O que ver |
|---|---|
| "Não foi possível abrir o banco criptografado" | A chave não é a deste arquivo: `database_key status` |
| "O banco já existe, mas a chave dele não está..." | Importe a chave; acontece ao mover a pasta ou trocar de máquina |
| "Origem da requisição não autorizada" | O endereço usado não está em `COTINGA_ALLOWED_ORIGINS` |
| "Muitas tentativas de login" | Dez falhas por e-mail, ou trinta por endereço, em 15 minutos; reiniciar zera |
| Um preço parado | O estado da atualização em Investimentos diz a fonte e o erro |
| Lentidão | O log do backend mostra toda requisição acima de 0,5 s |
