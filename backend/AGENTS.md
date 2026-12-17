# Regras do backend

Somam-se às da [raiz](../AGENTS.md). As pastas, o caminho de uma rota e as
tabelas estão no [README](README.md).

## Onde cada coisa fica

- Um pacote só importa das
  [camadas](../docs/arquitetura.md#camadas-do-backend) abaixo dele, e uma
  classe de ativo não importa outra. Importar dentro de uma função não
  contorna a regra: `uv run lint-imports` também vê.
- O router valida, chama o serviço e traduz o erro. A regra de negócio fica
  no serviço; a conta, no `ledger.py` da classe.
- Posição, custo, resultado e imposto se recalculam das operações. Não grave
  um valor derivado como se fosse fonte.

## Contas

- Dinheiro, preço e quantidade são `Decimal` do início ao fim, nunca `float`.
  No banco, use `ExactDecimal` (`models.py`); nos cálculos,
  `financial_precision` (`core/decimals.py`).
- Um dado que falta vira `None` ou uma limitação na resposta, nunca zero nem
  um número plausível.
- O que a pessoa informou (IR, IOF, prazo, valor de um provento) vale mais
  que a estimativa.
- Vender além da posição exige `short_sale`. Sem ela, a API recusa e diz
  quanto há. A venda a descoberto não cria caixa nem patrimônio implícito: o
  uso desse dinheiro é decisão do investidor.
- A Evolução guarda o resultado enquanto `evolution_version`
  (`investments/evolution.py`) não muda. Se o cálculo passar a depender de
  outro dado, inclua-o ali; senão a tela mostra o número antigo.

## API

- Todo serviço recebe o `user_id` da sessão e filtra por ele.
- Gravação pede `Authenticated`, `CsrfProtected` e `TrustedOrigin`
  (`dependencies.py`).
- Criar leva `submission_id`, para repetir sem duplicar; editar e excluir
  levam a `version` lida.
- A mensagem de erro sai pronta para a tela, em português.

## Banco

- Tabelas, colunas e atributos em `snake_case`; tabelas no plural.
- Instantes em UTC, com `UtcDateTime`: um `datetime` sem fuso é recusado.
- Mudou `models.py`? Crie uma
  [migração](../docs/operacao.md#migrações). Nunca edite uma que já foi
  aplicada.

## Fontes e segundo plano

- Um módulo de `sources/` baixa, lê e guarda em cache; não conhece a
  carteira.
- Arquivo que falha ou vem vazio não apaga o que já havia.
- Toda atualização termina num estado, pronto ou com o erro, e uma falha não
  para a fila.
- Trecho longo de processador, em segundo plano, passa por `cpu_lane`
  (`background.py`), para não travar as telas.

## Testes

- Ficam em `tests/<pacote>/` e não usam a rede: as fontes recebem arquivos
  inventados.
