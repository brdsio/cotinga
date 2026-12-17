# Operações

Não há uma tela que liste as operações de todas as classes. Cada operação é
vista, editada e excluída na página do seu investimento. A lista completa
existe só na API, em `GET /api/movements`.

| O que fazer | Onde |
| --- | --- |
| Registrar | menu "Registrar operação" de `/investments` ou a página do investimento |
| Importar notas | `/investments/import` |
| Ver, editar e excluir | "Histórico do investimento" em `/investments/[instrumentId]` |
| Listar tudo, com filtros | `GET /api/movements` |

Um investimento já encerrado continua acessível por `/investments/closed`.

## No histórico do investimento

Cada operação registrada tem um menu de ações.

| Classe | Ações |
| --- | --- |
| Bolsa | Editar, Repetir e Excluir operação |
| Fundos e previdência | Editar e Excluir movimentação |
| Tesouro Direto | Editar e Excluir operação; Editar e Excluir cupom |
| Títulos bancários | Editar e Excluir operação |
| Crédito privado | Editar e Excluir operação |

O que o app calcula não tem edição nem exclusão: come-cotas, taxa de custódia,
vencimentos e pagamentos vindos das fontes. Os proventos da bolsa têm
[correção própria](../classes/bolsa.md#correção-pelo-extrato).

Só a bolsa filtra o histórico: Todos, Operações ou Proventos, quando há oito
eventos ou mais e dos dois tipos. Com portfólio ou plataforma no endereço, a
página mostra só as operações dali.

### Editar

O formulário é o do registro, já preenchido. Salvar refaz o histórico inteiro
do investimento. Se a conta deixar de fechar, por exemplo com uma venda maior
que o saldo do dia, nada é gravado e a tela diz o motivo.

A edição leva a versão da operação. Se ela mudou em outra janela, a API recusa
com 409, para uma alteração não apagar a outra.

### Repetir

Existe na bolsa. Abre uma operação nova com os dados da escolhida. A original
não muda.

### Excluir

A tela pede confirmação, e o foco começa em "Cancelar". Também exige a versão
atual. A exclusão é recusada se uma operação posterior depende desta.

A exclusão é lógica: a operação sai de todas as contas, mas o registro e o
estado anterior ficam no banco. Não há tela para desfazer. Ao excluir a última
operação, a tela volta à carteira.

Excluir operações que vieram de uma nota não apaga o registro da nota. Ela
continua como já importada e é pulada numa nova importação.

## Lista pela API

`GET /api/movements` devolve as operações de todas as classes, da mais nova
para a mais antiga. As excluídas não aparecem. Não há paginação.

| Filtro | Efeito |
| --- | --- |
| `start` | a partir desta data, inclusive |
| `end` | até esta data, inclusive |
| `portfolio_id` | só este portfólio |
| `investment_account_id` | só esta plataforma |

Início depois do fim dá 422. Portfólio ou plataforma de outra pessoa dá 404.

Cada item traz o investimento (nome, classe e segmento da API), tipo, data,
quantidade, preço unitário, custos, valor bruto, portfólio, plataforma e a nota
de origem, se houver. A lista serve para conferir o que já foi registrado
antes de registrar mais.

| Classe | Tipos |
| --- | --- |
| Bolsa | `buy`, `sell` |
| Fundos e previdência | `subscription`, `redemption` |
| Tesouro Direto | `bond_purchase`, `bond_sale`, `bond_coupon` |
| Títulos bancários | `bank_buy`, `bank_redeem`, `bank_redeem_all` |
| Crédito privado | `debt_buy`, `debt_sell`, `debt_interest`, `debt_amortize` |

## Gravação

Todas as classes seguem as mesmas regras:

- o registro leva um identificador de envio, e repeti-lo não duplica;
- edição e exclusão exigem a versão atual e guardam o antes e o depois;
- o histórico tem de continuar fechando depois da mudança.

Registrar, editar e excluir usam a rota de cada classe:
`/api/<segmento>/movements`, com o número da operação no fim para editar ou
excluir. Os segmentos são `listed`, `funds`, `government-bonds`,
`bank-securities` e `corporate-debt`.

## Onde está no código

- `backend/app/investments/movements.py`: a lista de todas as classes.
- `backend/app/core/asset_movements.py`: registro, edição e exclusão fora da
  bolsa.
- `backend/app/listed/services.py`: o mesmo para a bolsa.
- `frontend/components/investments/timeline.tsx`: o histórico da bolsa.
  As outras têm o seu, como `frontend/components/funds/timeline.tsx`.
- `frontend/components/investments/instrument-details.tsx`: confirmação e
  exclusão.
- `backend/tests/investments/test_movements.py`: testes da lista.
