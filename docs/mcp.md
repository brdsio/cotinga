# Servidor MCP

O Cotinga tem um servidor MCP: com ele, um assistente (Claude Code, Claude
Desktop ou outro cliente) consulta a sua carteira e, se você confirmar,
registra e corrige operações.

Ele roda na sua máquina, é iniciado pelo próprio assistente e conversa com
ele por stdio; não abre porta de rede. **O que o assistente consulta é
enviado ao provedor do modelo**, como qualquer texto da conversa.

## Configurar

Abra o app e crie a conta antes. Use a configuração que corresponde à
instalação do Cotinga para acessar o banco e a chave dessa instalação.

### Cotinga no Docker

Com o serviço `backend` rodando, configure o cliente para iniciar o MCP
dentro do próprio contêiner. Substitua o caminho pelo caminho absoluto do
`compose.yaml` no seu computador.

```json
{
  "mcpServers": {
    "cotinga": {
      "command": "docker",
      "args": ["compose", "-f", "/caminho/cotinga/compose.yaml", "exec", "-T", "backend", "python", "-m", "app.mcp_server"]
    }
  }
}
```

### Cotinga instalado localmente

No Claude Code:

```sh
claude mcp add cotinga -- uv --directory /caminho/cotinga/backend run python -m app.mcp_server
```

Num cliente configurado por JSON:

```json
{
  "mcpServers": {
    "cotinga": {
      "command": "uv",
      "args": ["--directory", "/caminho/cotinga/backend", "run", "python", "-m", "app.mcp_server"]
    }
  }
}
```

| Opção | Efeito |
|---|---|
| `--email voce@exemplo.com` | Escolhe a conta; só é preciso quando o banco tem mais de uma (ou use `COTINGA_MCP_EMAIL`) |
| `--read-only` | Deixa só as ferramentas de consulta da carteira |

O servidor usa o mesmo banco, a mesma chave e as mesmas
[variáveis](operacao.md#variáveis) do app, e pode rodar com ele aberto.

## Consultar

| Ferramenta | Responde |
|---|---|
| `portfolios` | Os portfólios e as contas, com os ids que as outras pedem |
| `positions`, `closed_positions` | O que você tem e o que encerrou |
| `movements` | As operações de um período, de todas as classes |
| `investment_details` | Um investimento por inteiro: lotes, operações, proventos, rentabilidade |
| `allocation`, `liquidity`, `guarantees` | As telas de mesmo nome |
| `income_tax` | A apuração do ano e a declaração |
| `portfolio_evolution`, `benchmark_changes` | A rentabilidade no período e a dos índices |

Cada uma usa o serviço da tela correspondente, então os números são os
mesmos. As séries diárias ficam de fora ou vêm resumidas por mês.

## Alterar

Toda alteração tem dois passos:

1. **Preparar.** A ferramenta executa o registro de verdade, com todas as
   validações, dentro de uma transação que é desfeita. Devolve um
   `change_id`, o antes, o depois, a posição que resta e os avisos, como o
   de já existir uma operação igual. Nada foi gravado.
2. **Confirmar.** `confirm_changes` executa de novo e grava. Se a carteira
   mudou nesse meio-tempo e o resultado seria outro, recusa e pede para
   preparar de novo. Confirmar duas vezes grava uma só.

| Ferramenta | Prepara |
|---|---|
| `record_listed_trade`, `record_fund_movement`, `record_government_bond_movement`, `record_bank_movement`, `record_corporate_debt_movement` | Um registro novo |
| `edit_` + os mesmos nomes | A correção de um registro; substitui a operação inteira |
| `delete_movement` | A exclusão, de qualquer classe |
| `set_fund_tax_regime`, `set_fund_redemption_terms` | A tabela de IR e o prazo de resgate de um fundo, ou que ele é fechado |
| `record_distribution_receipt` | O recebimento de um provento |
| `create_portfolio`, `rename_portfolio`, `create_account`, `edit_account` | Portfólios e plataformas |

Para achar o que registrar: `search_funds`, `search_fixed_income` e
`reference_price` (a cota ou o preço de um dia). Elas leem só o que o app já
baixou.

Três coisas a saber:

- **A trava é a permissão do seu assistente.** Só `confirm_changes` é
  anotada como ferramenta que altera dados. Deixe o assistente pedir
  permissão nela: o servidor não tem como saber se quem confirmou foi você.
- Várias mudanças confirmadas juntas são gravadas em ordem, uma a uma. A
  primeira que falhar interrompe as seguintes; as anteriores ficam.
- Um resgate que depende de uma aplicação nova só pode ser preparado depois
  que a aplicação for confirmada. O que foi preparado e não confirmado se
  perde quando o assistente encerra o servidor.

Senha, dados da conta e importação de notas ficam só nas telas.

## Os preços do que foi registrado

O servidor não baixa nada. Ele marca o investimento como pendente e o app,
se estiver aberto, o põe na fila em cerca de dez segundos. Com o app
fechado, isso acontece na próxima vez que ele abrir.

## No código

`backend/app/mcp_server/`: `server.py` (consultas), `catalog.py` (buscas),
`writing.py` (o que prepara), `changes.py` (preparar e confirmar),
`failures.py` (erros), `sources.py` (dados públicos), `investor.py` (a
conta). Testes em `backend/tests/mcp_server/`.
