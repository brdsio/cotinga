# Cotinga

Aplicativo de código aberto para acompanhar investimentos pessoais no
Brasil. Você registra as operações; o Cotinga busca preços e proventos em
fontes públicas e calcula posição, rentabilidade e imposto de renda. Tudo
fica num banco criptografado na sua máquina.

| Classe | O que cobre |
|---|---|
| [Bolsa](docs/classes/bolsa.md) | Ações, FIIs, ETFs e BDRs, digitados ou lidos da nota de corretagem |
| [Fundos e previdência](docs/classes/fundos-e-previdencia.md) | Fundos de investimento, FIP, PGBL e VGBL |
| [Tesouro Direto](docs/classes/tesouro-direto.md) | Todos os títulos, com cupons e vencimento |
| [Títulos bancários](docs/classes/titulos-bancarios.md) | CDB, RDB, LC, LCI, LCA e LCD |
| [Crédito privado](docs/classes/credito-privado.md) | Debêntures, CRI e CRA |

O código é distribuído sob a [GNU AGPL v3.0](LICENSE): quem oferecer uma
versão modificada como serviço precisa publicar o código dela.

<img width="1506" height="803" alt="evolucao" src="https://github.com/user-attachments/assets/d9eb11bc-f5a2-4fc9-b5b1-c207710f84d2" />

## Rodar com Docker

```sh
docker compose up --build -d
```

Abra `http://localhost:3000`. O banco do Docker é separado do da execução
local e tem chave própria.

> **Guarde a chave do banco.** Ela é criada na primeira execução, fora da
> pasta do projeto, e sem ela o banco não abre. Veja
> [como exportar](docs/operacao.md#a-chave-do-banco).

## Usar com um assistente via MCP

Inicie o Cotinga, crie sua conta e abra a pasta do projeto em um assistente
com suporte a MCP, como o Claude Code. Peça ao assistente para configurar a
conexão. Você pode usar este pedido:

> Leia `docs/mcp.md` e configure o servidor MCP do Cotinga neste assistente.
> Use a instalação do Cotinga que já está rodando e confirme que as
> ferramentas do servidor aparecem.

O [guia do MCP](docs/mcp.md#configurar) tem a configuração para Docker,
instalações locais e clientes configurados por JSON.

## Documentação

| Você quer | Leia |
|---|---|
| Começar a usar | [Primeiros passos](docs/uso.md) |
| Configurar, guardar a chave, fazer backup, atualizar | [Operação](docs/operacao.md) |
| Entender o que uma tela mostra | [Investimentos](docs/telas/investimentos.md), [Operações](docs/telas/operacoes.md), [Evolução](docs/telas/evolucao.md), [Imposto de renda](docs/telas/imposto-de-renda.md), [Alocação](docs/telas/alocacao.md), [Liquidez](docs/telas/liquidez.md), [Garantias](docs/telas/garantias.md), [Conta e navegação](docs/telas/conta-e-navegacao.md) |
| Saber de onde vêm os preços | [Dados de mercado](docs/dados-de-mercado.md) |
| Entender o código | [Arquitetura](docs/arquitetura.md), [backend](backend/README.md), [frontend](frontend/README.md), [interface](docs/interface.md) |
| Contribuir | [Como contribuir](CONTRIBUTING.md), [regras](AGENTS.md), [segurança](SECURITY.md) |
| Consultar as condições de uso e o tratamento de dados | [Termos de Uso](docs/termos.md) e [Política de Privacidade](docs/privacidade.md) |
