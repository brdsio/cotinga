# Investimentos

A carteira do investidor: o que ele tem, o que já encerrou e a página de cada
investimento. Vale para todas as classes; as regras de cada uma estão nas
páginas de `docs/classes`.

| Rota | O que mostra |
| --- | --- |
| `/investments` | a carteira aberta |
| `/investments/closed` | as posições encerradas |
| `/investments/[instrumentId]` | os detalhes de um investimento |
| `/investments/import` | a importação de [notas de corretagem](../classes/bolsa.md#importação-de-nota-de-corretagem) |

## Carteira aberta

No alto ficam o total e o portfólio escolhido. Com dois ou mais portfólios, o
seletor fica na trilha de navegação. Portfólio e ordenação vão no endereço.

| Resumo | Conta |
| --- | --- |
| Valor atual | soma das posições com preço |
| Valor investido | custo do que ainda está em carteira |
| Resultado | com proventos, antes do IR; percentual ponderado pelo tempo |
| Proventos | o que já foi contabilizado |

Com ativo em outra moeda não há resumo, porque não há câmbio. Se falta preço a
alguma posição, o total é parcial e o peso na carteira não aparece.

| Coluna | Conteúdo |
| --- | --- |
| Ativo | nome e tipo |
| Var. dia | preço contra o fechamento do pregão anterior |
| Valor atual | valor e, abaixo, o preço unitário |
| Resultado | valor e percentual |
| % da carteira | peso no total |

A ordem inicial é por valor atual, do maior para o menor. Linhas sem o dado
ficam no fim. A Var. dia mostra um traço quando não há valor anterior para
comparar, como no dia da compra de um CDB; "Indisponível" quer dizer que falta
o preço. A lista tem páginas de 50, ajustáveis de 10 a 50. Títulos
bancários de mesmo emissor, indexador e taxa viram uma linha que se
expande; a Var. dia dela considera só os títulos que têm variação.

O resultado mostra, ao passar o mouse ou focar, quanto é valorização e quanto
é provento.

### Registrar operação

| Grupo | Opções |
| --- | --- |
| Bolsa | Operação na bolsa; Importar notas de corretagem |
| Fundos | Fundo de investimento |
| Previdência | PGBL e VGBL |
| Renda fixa | Tesouro Direto; emissões bancárias; Debênture; CRI e CRA |

Cada opção abre o formulário da classe:
[bolsa](../classes/bolsa.md),
[fundos e previdência](../classes/fundos-e-previdencia.md),
[Tesouro Direto](../classes/tesouro-direto.md),
[títulos bancários](../classes/titulos-bancarios.md) e
[crédito privado](../classes/credito-privado.md).

Quando uma operação zera um investimento, a tela avisa e oferece "Ver
encerrados".

## Posições encerradas

`/investments/closed` só entra no menu, como "Encerrados", depois que algo foi
encerrado. Um investimento está encerrado quando todas as plataformas do
escopo estão zeradas.

O resumo mostra Resultado, Valorização, Proventos e Imposto. A tabela traz
ativo, abertura, fechamento e resultado. Proventos e Imposto só aparecem se
alguma linha os tiver. A ordem inicial é por resultado.

- Abertura é a primeira operação e fechamento, a última. Quem zerou e voltou
  a comprar tem todos os ciclos somados.
- Imposto é o que foi retido: IR, IOF e come-cotas. O percentual já o desconta.
- O IR da bolsa não entra aqui, porque é pago por DARF. Veja
  [imposto de renda](imposto-de-renda.md).
- Numa venda a descoberto, o percentual é sobre o valor vendido.

## Página de detalhes

O endereço é o mesmo para qualquer classe. A página pergunta à API a classe do
investimento e carrega os detalhes dela. Portfólio e plataforma no endereço
restringem tudo ao escopo; um escopo inválido dá "não encontrado".

De cima para baixo:

1. nome, descrição, estado dos preços e o botão de registrar;
2. avisos que pedem ação do investidor, quando há;
3. o resumo da posição;
4. os gráficos;
5. a divisão da posição: por plataforma na bolsa, por compra ou aplicação nas
   outras classes;
6. o "Histórico do investimento".

Uma nova operação já vem com o portfólio e a plataforma do escopo, ou com os
únicos usados nesse investimento.

### Gráficos

"Preço e eventos" (ou "Cota e eventos") mostra o preço nas unidades de hoje.
Ele não é ajustado por proventos. "Evolução financeira" mostra o valor da
posição, o valor investido e os proventos acumulados.

| Marca | Evento |
| --- | --- |
| Triângulo para cima | compra ou aplicação |
| Triângulo para baixo | venda, resgate ou vencimento |
| Cifrão em círculo | provento, cupom ou parcela |
| Losango | evento de quantidade ou come-cotas |

Ao passar sobre uma marca de provento, a dica mostra o valor por unidade
e o total da posição. A data de pagamento só aparece quando conhecida.
Cada provento tem seu próprio bloco. A dica arredonda valores por unidade
abaixo de um real para até quatro casas decimais, preservando a precisão
de valores menores que R$ 0,0001. O total usa o valor original.

Índices de comparação podem ser ligados. Partem do primeiro preço do gráfico,
e a tela avisa quando reinvestem proventos. O padrão é o CDI; ações e fundos
de ações ganham o Ibovespa, e FIIs, o IFIX.

Falta de dados é mostrada como falha na linha, nunca ligada por estimativa.
Séries longas são resumidas, mantendo máximas, mínimas e dias com evento. O
botão "Ver dados" abre a mesma série em tabela.

### Linha do tempo

Do mais novo para o mais antigo: operações, proventos, eventos de quantidade,
cupons, come-cotas e vencimentos. O que o app calculou não tem menu de ações.
O que foi registrado pode ser editado e excluído, como descrito em
[operações](operacoes.md).

Na bolsa há mais:

- filtros Todos, Operações e Proventos, a partir de oito eventos e se houver
  dos dois tipos;
- marcas "Day trade" e "Posição zerada após N dias";
- "Verificando na B3" e "Conferir na B3", sobre a conferência da operação;
- a origem de cada provento, com link para o documento.

## Atualização de preços

Ao abrir a carteira, e a cada 60 segundos com ela visível, a tela pede as
cotações da bolsa. O servidor decide se há o que buscar. Não é preciso apertar
nada.

A linha de estado da carteira diz o que ocorre:

| Texto | Quando |
| --- | --- |
| Baixando dados | arquivos das fontes a caminho |
| Atualizando ações, fundos, Tesouro Direto… | há itens na fila |
| Falha ao atualizar … | alguma atualização falhou |
| Última atualização às … | tudo em dia |

Clicar nela mostra o item em andamento, a fila, as falhas e a última
atualização completa. A cotação de minuto em minuto não é anunciada. Os
investimentos encerrados são atualizados depois dos abertos.

Um investimento recém-registrado entra na tabela antes de o preço chegar.
Enquanto ele estiver atualizando, a tela consulta a busca a cada 2 segundos e
recarrega a tabela quando ela termina, com preço ou com erro.

Na página de detalhes, a linha mostra as etapas do ativo e some quando está
tudo em dia. Na bolsa são Cotações, Verificação das operações e Proventos. Em
bolsa, fundos e Tesouro Direto, o botão ao lado do histórico pede uma
atualização na hora. Títulos bancários são calculados pela taxa: não têm fila
nem estado.

As fontes e os horários estão em [dados de mercado](../dados-de-mercado.md).

## Links de registrar

Um endereço de `/investments` pode abrir um formulário preenchido:

```text
/investments?register=listed&operation=buy&asset=PETR4&quantity=100
```

O link nunca salva: o investidor confere e confirma. Ao fechar o formulário, o
endereço é limpo. Valor inválido é ignorado, e o campo fica em branco.

| Parâmetro | Valores |
| --- | --- |
| `register` | `listed`, `funds`, `pension`, `government-bonds`, `bank-securities`, `corporate-debt`, `debentures`, `securitized` |
| `operation` | `buy`, `sell` ou, em CRI e CRA, `payment`; aceita sinônimos como `redemption` |
| `asset` | código, CNPJ ou nome |
| `date`, `maturity` | `aaaa-mm-dd` ou `dd/mm/aaaa` |
| `quantity`, `price`, `fees`, `amount`, `rate` | número, com vírgula ou ponto |
| `portfolio`, `account` | identificador ou nome |
| `plan`, `regime` | plano e tributação de fundos e previdência |
| `product`, `indexer`, `daily` | produto, indexador e liquidez diária |
| `payment` | `interest` ou `amortization` |

Um nome de ativo só é reconhecido se for exato ou se apenas um o contiver. A
rota `/llms.txt` descreve esses links para assistentes de IA.

## Onde está no código

- `frontend/components/investments/portfolio-view.tsx`: a carteira.
- `frontend/components/investments/closed-positions-view.tsx`: encerrados.
- `frontend/components/investments/instrument-details.tsx`: base da página de
  detalhes; cada classe tem a sua, como
  `frontend/components/listed/details-view.tsx`.
- `frontend/components/investments/history-charts.tsx` e
  `frontend/components/investments/timeline.tsx`: gráficos e linha do tempo.
- `frontend/components/investments/portfolio-activity.tsx` e
  `frontend/components/investments/market-data-status.tsx`: estado dos preços.
- `frontend/lib/investments/register-link.ts` e
  `frontend/lib/investments/agent-guide.ts`: links de registrar.
- `backend/app/investments/positions.py`: junta as posições das classes.
- `backend/app/routers/portfolio.py`: a API.
