# Bolsa

Esta classe cobre o que se negocia na B3 em reais: ações, FIIs, Fiagros,
FI-Infra, FIP-IE, ETFs, BDRs e BDRs de ETF. O investidor registra compras e
vendas, uma a uma ou por nota de corretagem em PDF. Proventos, desdobramentos,
grupamentos e bonificações entram sozinhos.

De onde vêm preços, eventos e o tipo de cada ativo:
[dados de mercado](../dados-de-mercado.md).

## Operações

Uma operação é compra ou venda de um código, num dia, num portfólio e numa
plataforma.

| Campo | Regra na API |
| --- | --- |
| Código | 4 a 12 letras e números; vira maiúsculo |
| Data | não pode ser futura |
| Quantidade | maior que zero, até 8 casas |
| Preço unitário | maior que zero, até 10 casas |
| Custos | zero ou mais, até 8 casas |
| Plataforma | conta em reais |

O preço aceita dez casas porque a nota de corretagem grava a média dos
negócios, e editar essa operação devolve o mesmo número.

O ativo não precisa existir antes: a primeira operação com o código o cria.
Cada envio do formulário leva um identificador. Repetir o mesmo envio devolve
a operação já gravada, sem duplicar.

### Conferência com a B3

Ao salvar, o código e a data são comparados com as cotações oficiais:

- dia sem pregão, código que ainda não era negociado ou que já não era: a
  operação é recusada com o motivo;
- arquivo do ano ainda não baixado: a operação é salva e conferida depois. Se
  a conferência falhar, a página de detalhes avisa e oferece "Editar operação".

Um código que mudou de nome vale: a conferência segue a cadeia de códigos do
mesmo papel. A conferência não ocorre para datas anteriores ao primeiro ano
do histórico da B3.

### Edição e exclusão

Editar e excluir refazem todo o histórico do ativo. Se uma venda posterior
ficar sem cobertura, nada é gravado. A exclusão é lógica, e cada alteração
guarda o antes e o depois.

Mudar só preço ou custos preserva os proventos já conferidos. Mudar código,
portfólio, plataforma, data ou quantidade recalcula os automáticos e marca
para revisão os corrigidos à mão.

O caminho na tela está em [operações](../telas/operacoes.md).

## Custo médio e resultado

A conta é feita por portfólio e plataforma. Uma venda nunca consome unidades
de outra plataforma ou de outro portfólio.

- Compra: soma ao custo `quantidade × preço + custos`.
- Venda: recebe `quantidade × preço − custos` e baixa o custo médio das
  unidades vendidas. A diferença é o resultado realizado.
- Resultado: realizado, mais a valorização do que resta, mais proventos. É
  antes do IR.

O percentual é ponderado pelo tempo: comprar mais depois não dilui o que já
se ganhou. A conta é a de [evolução](../telas/evolucao.md). Se a primeira
operação foi uma venda, essa conta não se aplica.

O preço é a cotação do dia, se não for mais antiga que o último fechamento;
senão, o fechamento. Sem preço, valor e resultado ficam indisponíveis.

## Venda a descoberto

Vender mais do que se tem, naquele dia e naquela plataforma, é recusado. A
mensagem diz quanto havia. O investidor corrige os dados ou confirma a venda a
descoberto. A confirmação existe porque, na maioria das vezes, falta registrar
uma compra.

Confirmada a venda:

- o que havia é vendido e o excedente abre uma posição negativa, com custo
  igual ao valor líquido recebido, em negativo;
- a compra seguinte cobre primeiro o que está vendido e realiza o resultado;
  o que sobra vira posição comprada;
- a posição vendida não recebe nem paga proventos no app.

Se depois for registrada uma compra anterior que cobre a venda, ela volta a
ser uma venda comum. Excluir essa compra faz o app perguntar de novo.

## Eventos de quantidade

| Evento | Efeito |
| --- | --- |
| Desdobramento | mais unidades, mesmo custo |
| Grupamento | menos unidades, mesmo custo |
| Bonificação | mais unidades, mesmo custo |

O evento vale na abertura do dia: a compra feita na própria data já está nas
unidades novas. Cada plataforma fica só com unidades inteiras, arredondadas
para baixo a cada evento, como na custódia. O dinheiro do leilão das frações
não é estimado. O custo total não muda.

A tela mostra quantidades e preços nas unidades de hoje. Os valores da época
ficam na linha "Na operação". Um fechamento cuja base não se conhece não é
convertido através de um desdobramento: fica sem preço.

## Proventos

### Quem tem direito

Com a data-com informada, contam as unidades ao fim daquele dia. Só com a data
ex, contam as operações anteriores a ela. Sem nenhuma das duas, o direito não
é calculado. O valor por unidade é usado nas unidades da época.

### Lançamento automático

O provento é lançado na data de pagamento. Sem ela, na data ex, por convenção:
isso não prova que o dinheiro entrou.

| Situação na tela | Significado |
| --- | --- |
| Contabilizado | lançado e somado ao resultado |
| A receber | pagamento futuro; fora do resultado |
| A confirmar | faltam dados, ou eles se contradizem |
| Recebimento a revisar | corrigido à mão e a base mudou depois |

Sem imposto informado pela fonte, o líquido é igual ao bruto e o imposto fica
desconhecido. A exceção é o JCP de documento oficial sem alíquota: ele não é
lançado, e a tela pede para conferir o extrato.

Se o código "ex" muda nas cotações da B3 e nenhum evento conhecido explica a
mudança, a página avisa "Possível provento não encontrado".

### Correção pelo extrato

"Editar recebimento" grava bruto, imposto, líquido, data, observação e a
plataforma em que o dinheiro caiu. A data não pode ser futura nem anterior ao
direito. Em branco, mantém a já gravada ou usa a do pagamento.

A correção nunca é sobrescrita pela atualização de dados. Se o evento ou a
quantidade com direito muda, ela fica marcada para revisão. "Restaurar cálculo
automático" a desfaz. Cada mudança fica na auditoria.

## Imposto

A carteira mostra resultados antes do IR. A apuração mensal, o DARF e a
declaração estão em [imposto de renda](../telas/imposto-de-renda.md). Em
resumo:

| Tipo | Venda comum | Day trade |
| --- | --- | --- |
| Ações | 15%; isenta se as vendas do mês somam até R$ 20 mil | 20% |
| ETF, BDR e BDR de ETF | 15% | 20% |
| FII e Fiagro | 20% | 20% |
| FI-Infra e FIP-IE | isenta | isenta |
| ETF de renda fixa | retido na fonte, fora do DARF | retido na fonte |

O custo médio do imposto junta todas as plataformas do portfólio. Por isso
pode diferir do custo médio mostrado na carteira, que é por plataforma.

## Importação de nota de corretagem

A tela é `/investments/import`. Ela aceita notas no padrão SINACOR, em PDF com
texto. PDF só de imagem é recusado; PDF com senha pede a senha. O arquivo não
é guardado: ficam número, datas, valores, custos, IRRF e líquido da nota.

| Limite | Valor |
| --- | --- |
| Arquivos por vez | 60 |
| Tamanho por arquivo | cerca de 10 MB |
| Tamanho total | cerca de 45 MB |
| Páginas por PDF | 200 |

### O que é lido

Só entram os mercados à vista e fracionário. O `F` do fracionário sai do
código. Os negócios de um mesmo ativo e lado viram uma operação, pelo preço
médio. Os custos são rateados pelo valor de cada uma. O IRRF é rateado só
entre as vendas e fica separado dos custos. É day trade o ativo com compra e
venda na mesma nota, ou com a marca `D` da corretora.

### Conferências

A nota só é importada se fechar: quantidade vezes preço com o valor da linha,
totais de compras e vendas, custos e líquido. Uma nota com problema barra a
importação; dá para removê-la e importar as outras. Tudo entra junto ou nada
entra.

- Nota repetida: reconhecida por CNPJ da corretora e número, e pulada.
- Corretora: identificada pelo CNPJ, senão por nome único. Com uma conta em
  reais, é usada; sem conta, é criada; com várias, ou corretora desconhecida,
  o investidor escolhe.
- Ticker: notas antigas trazem só o nome do papel. A tela sugere códigos e o
  investidor confirma. A escolha vale para as próximas notas.
- Venda acima do saldo: antes de perguntar sobre venda a descoberto, o app
  busca desdobramentos e bonificações que a expliquem.

## Formulário

"Operação na bolsa" abre com as abas Compra e Venda. O portfólio só aparece
quando não há exatamente um. O campo Data só aceita dias de pregão. A
quantidade é um número inteiro.

O preço é sugerido: o fechamento, para data passada, ou a última cotação, para
hoje. Um preço digitado nunca é trocado pela sugestão. Custos em branco valem
zero. O rodapé mostra o valor bruto e o desembolso ou a receita líquida.

Não há campo de IRRF nem de day trade: esses dados só vêm da nota, e editar a
operação importada não os muda.

O formulário também abre preenchido por link, descrito em
[investimentos](../telas/investimentos.md#links-de-registrar).

## Detalhes

A página `/investments/[instrumentId]` é comum a todas as classes e está em
[investimentos](../telas/investimentos.md#página-de-detalhes). Na bolsa, o
resumo tem quatro números:

| Posição aberta | Posição encerrada |
| --- | --- |
| Valor atual | Total vendido |
| Valor investido e preço médio | Valor investido |
| Resultado | Resultado |
| Proventos | Proventos |

Com mais de uma plataforma ou portfólio, a tabela "Composição da posição"
separa quantidade e custo.

## Onde está no código

- `backend/app/listed/ledger.py`: custo médio, venda a descoberto, eventos e
  direito a provento.
- `backend/app/listed/analytics.py`: proventos, histórico e resumo.
- `backend/app/listed/positions.py`: posições abertas e encerradas.
- `backend/app/listed/services.py`: registro, edição e correção de proventos.
- `backend/app/brokerage_notes/`: leitura, conferência e importação das notas.
- `backend/app/routers/listed.py` e `backend/app/routers/brokerage_notes.py`:
  a API.
- `frontend/components/listed/`: formulário, importação e detalhes.
- `backend/tests/listed/` e `backend/tests/brokerage_notes/`: testes.
