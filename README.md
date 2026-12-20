# Cotinga

**Acompanhe a construção do seu patrimônio.** Veja quanto você aplicou,
quanto sua carteira vale hoje e quanto cada investimento rendeu.

O Cotinga é um aplicativo de código aberto para quem investe no Brasil.
Você registra as operações ou importa notas de corretagem da bolsa.
O Cotinga busca preços e proventos em fontes públicas e guarda seus dados
em um banco criptografado na sua máquina.

[Site](https://usecotinga.com) · [Instalação](#rodar-com-docker) · [Como a cota é calculada](docs/telas/evolucao.md) · [Documentação](#documentação)

![Evolução do patrimônio e dos aportes líquidos desde a primeira aplicação](docs/screenshots/evolucao.webp)

_A carteira de demonstração é fictícia. As operações foram escolhidas para ilustrar as telas com preços históricos._

## Quanto veio dos aportes e quanto veio dos investimentos?

O gráfico de patrimônio acompanha duas linhas desde a primeira aplicação.
Uma mostra o valor da carteira e a outra, os aportes líquidos. A diferença
entre elas é o ganho ou a perda acumulada em reais. Se você reinvestir um
dividendo, o Cotinga reconhece que esse dinheiro veio da própria carteira.

## Quanto a carteira rendeu?

Um aporte aumenta o patrimônio. Por si só, ele deixa a cota inalterada.
O Cotinga calcula a rentabilidade antes do IR pela variação diária da cota,
com retorno ponderado pelo tempo. Os proventos de ações entram na data ex,
quando a ação passa a ser negociada sem direito ao pagamento.

Compare os retornos mensais com CDI, IPCA, Ibovespa, IFIX e outros índices.
Para avaliar o risco, consulte o drawdown, a volatilidade e o índice de Sharpe.
Na visão consolidada, o Cotinga calcula uma única cota a partir dos fluxos
e das posições de todos os portfólios.

[Consulte a metodologia](docs/telas/evolucao.md) · [Veja o cálculo no código](backend/app/core/time_weighted.py)

![Rentabilidade acumulada da cota, do CDI e do Ibovespa desde 2021](docs/screenshots/rentabilidade.webp)

<details>
<summary>Rentabilidade mensal e indicadores de risco</summary>

![Retornos mensais, anuais e acumulados da carteira e comparação com os índices](docs/screenshots/rentabilidade-mensal.webp)

![Drawdown desde o início e séries de volatilidade e Sharpe em janelas de um ano](docs/screenshots/risco.webp)

</details>

## Quanto cada investimento já rendeu?

O preço da ação ou da cota de um fundo conta só parte da história.
Nos [detalhes do investimento](docs/telas/investimentos.md), veja quanto
os dividendos, juros sobre capital próprio e rendimentos somaram ao retorno.
As duas telas abaixo mostram a mesma posição em Petrobras.

**Preço e eventos** marca compras, vendas e distribuições no gráfico de
preços sem ajuste por proventos. Em PETR4, os triângulos indicam as operações
e os cifrões, os proventos.

![Compras, duas vendas parciais e proventos no gráfico de preços de PETR4](docs/screenshots/investimento-acao.webp)

**Evolução financeira** compara o valor da posição com o custo das ações
que continuam em carteira. A terceira linha mostra os proventos acumulados.

![Evolução financeira de PETR4 com valor da posição, custo e proventos](docs/screenshots/investimento-evolucao.webp)

O **Histórico** reúne as operações e os eventos desde a primeira compra.
Na bolsa, você pode abrir o documento de origem de cada provento.

Mesmo depois da última venda, o resultado fica disponível em **Encerrados**.

<details>
<summary>Histórico de operações e proventos de PETR4</summary>

![Compra, dividendos e juros sobre capital próprio de PETR4 com datas e valores](docs/screenshots/historico.webp)

</details>

## A carteira no dia a dia

Organize portfólios por objetivo, prazo, classe de ativo, familiar ou cliente.
Reúna diferentes corretoras e acompanhe cada portfólio ou o conjunto.
Registre as operações, importe notas de corretagem ou peça ao seu agente
para cadastrá-las [pelo MCP](#usar-com-um-assistente-via-mcp). Veja a [alocação](docs/telas/alocacao.md) por classe
e ativo, os [prazos de resgate](docs/telas/liquidez.md) e a
[cobertura do FGC](docs/telas/garantias.md). Acompanhe a
[apuração mensal do DARF e a declaração anual](docs/telas/imposto-de-renda.md).

![Carteira consolidada com o resultado e a participação de cada investimento](docs/screenshots/investimentos.webp)

<details>
<summary>Alocação, liquidez e garantias</summary>

![Distribuição da carteira entre renda variável, renda fixa e alternativos](docs/screenshots/alocacao.webp)

![Prazos para o dinheiro ficar disponível e percentual acumulado por faixa](docs/screenshots/liquidez.webp)

![Valores cobertos pelo FGC por conglomerado financeiro](docs/screenshots/garantias.webp)

</details>

<details>
<summary>Apuração mensal do DARF</summary>

Acompanhe vendas isentas e tributáveis, prejuízos e o imposto devido.
Na demonstração, as vendas de IVVB11 geraram DARF em fevereiro, agosto
e novembro de 2026.

![Apuração do DARF de 2026 da mesma carteira, com valores e vencimentos](docs/screenshots/darf.webp)

</details>

### Investimentos disponíveis

| Classe | O que cobre |
|---|---|
| [Bolsa](docs/classes/bolsa.md) | Ações, FIIs, ETFs e BDRs, digitados ou lidos da nota de corretagem |
| [Fundos e previdência](docs/classes/fundos-e-previdencia.md) | Fundos de investimento, FIP, PGBL e VGBL |
| [Tesouro Direto](docs/classes/tesouro-direto.md) | Todos os títulos, com cupons e vencimento |
| [Títulos bancários](docs/classes/titulos-bancarios.md) | CDB, RDB, LC, LCI, LCA e LCD |
| [Crédito privado](docs/classes/credito-privado.md) | Debêntures, CRI e CRA |

## Por que criei o Cotinga

Criei o Cotinga para acompanhar meus próprios investimentos. Gosto de ver,
no mesmo gráfico, o dinheiro que fui aplicando ao longo dos anos e o
patrimônio que construí. Depois, acompanho a cota da carteira como faria
com a de um fundo.

Quando abro uma ação ou um fundo imobiliário, gosto de voltar à primeira
compra e ver quanto recebi em dividendos ou rendimentos desde então.
É assim que gosto de olhar para meus investimentos. Foi essa sequência
que guiou a organização das telas e a escolha dos gráficos.

Abri o código para que outras pessoas possam usar, estudar e adaptar o
Cotinga. O projeto é distribuído sob a [GNU AGPL v3.0](LICENSE).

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

Os dados que o assistente consulta são enviados ao provedor do modelo.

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
