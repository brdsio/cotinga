# Imagem do frontend (Next.js). O endereço do backend entra no build, porque
# o Next grava os rewrites de /api/* no build, e fica no ambiente, para as
# páginas que buscam a API no servidor (lib/api.ts).
#
# O build sai em modo standalone: .next/standalone traz o server.js e só os
# pacotes que ele usa, e a imagem final não leva node_modules inteiro.
FROM node:24-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci
COPY . .
ARG COTINGA_API_URL=http://backend:8000
ENV COTINGA_API_URL=$COTINGA_API_URL COTINGA_STANDALONE=1 NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:24-slim
ARG COTINGA_API_URL=http://backend:8000
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 \
    COTINGA_API_URL=$COTINGA_API_URL HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
