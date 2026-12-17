# Imagem do backend (FastAPI + SQLCipher). Suba-a pelo compose.yaml da raiz:
# o banco fica em /data e a chave dele, criada na primeira vez, em /keys, cada
# um no seu volume. A chave nunca entra na imagem.
FROM python:3.13-slim AS build
# O uv vem da imagem oficial e fica neste estágio: monta o ambiente, não roda o app.
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
# O ambiente fica fora de /app, para nenhum .venv da máquina entrar nele.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
# As dependências saem do uv.lock, com os hashes conferidos; --locked falha se
# o lock estiver atrás do pyproject.toml. Esta camada só refaz quando um dos
# dois muda, e o cache guarda os downloads entre um build e outro.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

FROM python:3.13-slim AS market-data
WORKDIR /app
COPY public-data.lock.json ./
COPY app/sources/public_data.py app/sources/data_packages.py ./app/sources/
RUN python -m app.sources.data_packages install

FROM python:3.13-slim
RUN useradd --uid 10001 --create-home cotinga \
    && mkdir /data /keys && chown cotinga:cotinga /data /keys && chmod 700 /keys
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
# O pyproject.toml vai junto: é dele que o backend lê a própria versão.
COPY pyproject.toml alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY --from=market-data /app/public_data ./public_data
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    COTINGA_DATABASE_PATH=/data/cotinga.db \
    COTINGA_DOCKER=1
USER cotinga
VOLUME /data /keys
EXPOSE 8000
# Qualquer resposta HTTP (401 sem sessão) quer dizer que a API está de pé.
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --start-interval=2s CMD \
    python -c "import urllib.request as u, urllib.error as e;\
exec('try: u.urlopen(\"http://127.0.0.1:8000/api/auth/me\", timeout=4)\nexcept e.HTTPError: pass')"
# Só o frontend, na rede do compose, chega aqui; ele repassa o X-Forwarded-Proto.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--forwarded-allow-ips", "*"]
