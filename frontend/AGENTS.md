<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

# Regras do frontend

Somam-se às da [raiz](../AGENTS.md). As pastas, as chamadas à API e os
testes estão no [README](README.md).

## Telas

- Antes de criar ou alterar uma tela, leia
  [Interface](../docs/interface.md), que diz como ela se desenha, e a página
  dela em `docs/telas` ou `docs/classes`, que diz o que mostra.
- Proponha a mudança de layout antes de implementar. Não acrescente abas,
  badges, linhas ou colunas sem pedido.
- Procure a peça pronta em `components/shared/` e `components/ui/` antes de
  criar outra.
- Todo formulário de operação segue a
  [mesma ordem de campos](../docs/interface.md#formulários).

## Dados

- As contas financeiras são do backend. Aqui se formata, soma linhas de
  tabela e recorta séries já calculadas. Para somar valores da API, use
  `sumDecimals` e `subtractDecimals` (`lib/investments/position-summary.ts`),
  que não passam por `number`.
- A página busca os dados no servidor, por `lib/api.ts`. Componente de
  cliente usa `lib/client.ts`, nunca `fetch` direto: é ele que põe o token
  CSRF.
- Nenhum tipo de resposta é escrito à mão. `lib/api-types.gen.ts` é gerado:
  não o edite.
- Quantia aparece por `components/shared/figure.tsx` ou `useMoney()`. Fora
  deles, o botão de ocultar valores não a alcança.
- Dado que a API não tem é "Indisponível", nunca zero. O que não se aplica é
  um travessão, com o motivo para o leitor de tela.

## Entregar

- Os testes não cobrem cliques, foco nem efeitos. Confira a tela no
  navegador e diga se a viu ou não.
- Respostas curtas e objetivas.
