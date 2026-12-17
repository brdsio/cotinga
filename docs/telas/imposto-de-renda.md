# Imposto de renda

Duas telas, sobre o mesmo cálculo:

- `/taxes` (DARF): o imposto da bolsa, apurado mês a mês.
- `/taxes/annual` (Declaração): o que vai na declaração anual, de todas as
  classes.

O menu mostra "Imposto de renda" depois da primeira operação. O item DARF só
aparece com uma operação na bolsa: nas demais classes, o imposto é retido na
fonte e só interessa à declaração.

Os números ajudam a preencher a declaração. Não substituem os informes de
rendimentos. O app não emite o DARF nem envia nada à Receita.

## Cada portfólio é um CPF

Isenção, prejuízos, IRRF e DARF são de cada portfólio. Nada é somado entre eles.
Sem `?portfolio_id=`, a tela mostra o primeiro.

Dentro do portfólio, todas as plataformas são o mesmo CPF. O custo médio é um
só, somando as compras de todas elas. Por isso pode diferir do custo por
plataforma que a carteira mostra.

## Apuração mensal

### Grupos de compensação

| Grupo | O que entra | Alíquota | Prejuízo compensa |
| --- | --- | --- | --- |
| Operações comuns | Ações, ETF e BDR | 15% | Só operações comuns |
| Day trade | Os mesmos ativos, no mesmo dia | 20% | Só day trade |
| FII e Fiagro | Com ou sem day trade | 20% | Só FII e Fiagro |

Casos à parte:

- **FI-Infra e FIP-IE**: ganho isento. Não formam prejuízo a compensar.
- **ETF de renda fixa** (lista ETF-RF da B3): tributado na fonte, como renda
  fixa. Fica fora do DARF e vai para a tributação exclusiva da declaração.
- **Ativo sem tipo conhecido**: fica fora do cálculo, com um aviso na tela.

### Resultado de uma venda

- O custo é o médio do CPF, com os custos da compra.
- O valor de venda é líquido dos custos da venda.
- Desdobramento e grupamento mudam a quantidade, não o custo. Frações são
  descartadas, por plataforma.
- Bonificação entra com custo zero. O valor atribuído pela empresa não está nas
  fontes do app. Isso pode aumentar o ganho apurado, nunca diminuir.
- Venda a descoberto realiza o resultado na recompra.

**Day trade** é compra e venda do mesmo ativo, no mesmo dia e na mesma
plataforma. A quantidade casada é apurada à parte e não entra no custo médio. O
restante do dia é operação comum, com as compras antes das vendas. O código
identifica o day trade pelas operações. A marcação da nota só decide em que
ficha o IRRF aparece.

### Isenção de R$ 20 mil

O ganho com ações é isento no mês em que as vendas delas somam até
R$ 20.000,00. O teste usa o valor bruto, antes dos custos. Só contam ações fora
de day trade: ETF, BDR e FII não entram na soma nem na isenção.

O prejuízo de um mês isento continua compensável.

### Do resultado ao DARF

Para cada mês, desde janeiro do ano da primeira operação:

1. O ganho de cada grupo é abatido do prejuízo acumulado dele. Prejuízos passam
   de um ano para outro.
2. O que resta é multiplicado pela alíquota. Os três impostos são somados.
3. O IRRF das notas abate o total. A sobra passa para os meses seguintes do
   mesmo ano e zera em janeiro: vai para a declaração.
4. Soma-se o saldo de DARF dos meses anteriores.
5. A partir de R$ 10,00, há DARF a pagar. Abaixo disso, o valor espera o mês
   seguinte, até na virada do ano.

O DARF tem código 6015 e vence no último pregão da B3 do mês seguinte. Em
dezembro, por exemplo, 31/12 não tem pregão e o vencimento é antes.

### A tela DARF

Uma tabela com todos os meses: vendas isentas e tributáveis, resultado, IR
devido, IRRF usado, DARF e vencimento. Um mês com movimento abre o detalhe: a
conta até o DARF e cada venda. O ano corrente vai até o mês atual. O endereço
guarda `year`, `month` (`01` a `12`) e `portfolio_id`.

A tela avisa sobre operações do ano que a B3 não confirmou. Elas entram como
foram registradas.

## Tabelas na fonte

As demais classes e os fundos usam as tabelas de
`backend/app/core/taxation.py`. Quando cada uma se aplica está na página da
classe: [fundos e previdência](../classes/fundos-e-previdencia.md),
[Tesouro](../classes/tesouro-direto.md),
[títulos bancários](../classes/titulos-bancarios.md) e
[crédito privado](../classes/credito-privado.md).

| Prazo em dias | Longo prazo | Curto prazo |
| --- | --- | --- |
| Até 180 | 22,5% | 22,5% |
| 181 a 360 | 20% | 20% |
| 361 a 720 | 17,5% | 20% |
| Acima de 720 | 15% | 20% |

| Outras | Alíquota |
| --- | --- |
| Fundo de ações | 15%, em qualquer prazo |
| Come-cotas | 15% no longo prazo, 20% no curto |
| Previdência, tabela progressiva | 15% retidos, com ajuste na declaração |

| Previdência, tabela regressiva | Alíquota |
| --- | --- |
| Até 2 anos | 35% |
| De 2 a 4 anos | 30% |
| De 4 a 6 anos | 25% |
| De 6 a 8 anos | 20% |
| De 8 a 10 anos | 15% |
| Acima de 10 anos | 10% |

O IOF incide sobre o ganho de resgates com menos de 30 dias. Vai de 96% no
primeiro dia a 3% no 29º. Só se aplica às tabelas de longo e curto prazo.

## Declaração anual

Sem `year`, a tela abre o ano anterior, que é o que se declara. Cada bloco só
aparece quando tem conteúdo, menos Bens e direitos.

### Bens e direitos

Cada bem aparece pelo **custo de aquisição** em 31/12 do ano anterior e do ano,
não pelo valor de mercado. No ano em curso, a segunda coluna é a posição de
hoje. Um bem vendido no ano ainda aparece, pela coluna anterior.

| Código | Nome na tela | O que entra |
| --- | --- | --- |
| 03.01 | Ações | Ações |
| 04.02 | Títulos sujeitos à tributação | Tesouro, CDB, RDB, LC e debêntures comuns |
| 04.03 | Títulos isentos de tributação | LCI, LCA, LCD, CRI, CRA e debêntures incentivadas |
| 04.04 | Ativos negociados em bolsa | BDR e BDR de ETF |
| 07.01 | Fundos com come-cotas | Fundos fora da tabela de ações |
| 07.02 | Fiagro | Fiagro |
| 07.03 | FII | FII |
| 07.04 | Fundos de ações | Fundos na tabela de ações |
| 07.06 | ETF | ETF de renda variável |
| 07.07 | FIP-IE | FIP-IE |
| 07.08 | ETF de renda fixa | ETF da lista ETF-RF |
| 07.10 | FI-Infra | FI-Infra |
| 99.06 | VGBL | VGBL, pelos aportes ainda em carteira |

Os códigos foram tirados da tabela do programa IRPF 2026. Confira-os a cada ano.

Multimercados saem no 07.01, mas a tela lembra que podem ir no 07.13. Vale o
código do informe do administrador.

PGBL não é um bem: a tela só cita o plano. As contribuições vão em Pagamentos
efetuados.

A tela mostra todos os bens, até os abaixo dos valores que dispensam a
declaração. Ela cita esses valores em "Sobre os bens".

### Rendimentos

| Ficha | O que entra | Código |
| --- | --- | --- |
| Isentos | Dividendos | 09 |
| Isentos | LCI, LCA, LCD, CRI, CRA e debêntures incentivadas | 12 |
| Isentos | Ganhos com ações até R$ 20 mil no mês | 20 |
| Isentos | Rendimentos de FII e Fiagro | 26 |
| Tributação exclusiva | Aplicações, fundos e ETF de renda fixa | 06 |
| Tributação exclusiva | JCP | 10 |
| Tributação exclusiva | Previdência na tabela regressiva | 12 |
| Tributáveis de pessoa jurídica | Previdência na tabela progressiva | |
| Dividendos de BDR | Rendimento recebido do exterior | |
| Pagamentos efetuados | Contribuições ao PGBL | 36 |

Os ganhos com FI-Infra e FIP-IE aparecem entre os isentos, sem código indicado.

Como cada valor é obtido:

- **Proventos da bolsa**: os recebimentos registrados no ano, pela data de
  crédito. Um crédito automático que ficou sem valor não entra. Sem o tipo
  informado, um provento com retenção é tratado como JCP; sem retenção, como
  rendimento nos fundos e ETF e como dividendo nas ações.
- **Fundos**: o ganho de cada resgate, antes do come-cotas das cotas
  resgatadas. O imposto soma IR, IOF e esse come-cotas.
- **Tesouro, títulos bancários e crédito privado**: o que entrou no ano
  (vendas, vencimentos, juros) menos o custo que saiu. A retenção inclui IR,
  IOF e taxas descontadas.
- **ETF de renda fixa**: o ganho das vendas. O IR retido pela corretora não está
  nas notas, e a tela o mostra como "Não confirmado".
- **Previdência**: no PGBL, o resgate inteiro; no VGBL, só o ganho. Um resgate
  sem tabela usa a dos aportes, se for uma só; senão, a regressiva.

Nas aplicações, o total do ano de cada investimento só aparece se for positivo:
perda não é declarada. Na tributação exclusiva, o que se declara é o valor
líquido.

### Renda variável

Uma tabela por ficha (operações comuns, FII e Fiagro, day trade), mês a mês:
resultado, prejuízo anterior, base, prejuízo a compensar, imposto e IRRF. O
prejuízo anterior de janeiro é o que veio de outros anos. Ao fim, a tela mostra
o IRRF não compensado no ano.

## Limites

- Prejuízos anteriores à primeira operação registrada não existem para o app.
- O app não registra DARF pago nem calcula multa por atraso.
- Só os tipos de ativo citados acima têm alíquota. Não há regra para opções,
  contratos futuros ou aluguel de ações.
- O carnê-leão dos dividendos de BDR não é calculado.
- Anos futuros são recusados.

## No código

- `backend/app/reports/income_tax.py`: custo médio do CPF, day trade, apuração
  mensal e proventos da bolsa.
- `backend/app/reports/tax_assets.py`: códigos dos bens e as demais classes.
- `backend/app/core/taxation.py`: as tabelas na fonte.
- `backend/app/routers/reports.py`: `GET /api/taxes`, usado pelas duas telas.
- `frontend/components/reports/income-tax-view.tsx`, `income-tax-month.tsx` e
  `income-tax-annual.tsx`: as telas. Os códigos dos rendimentos são texto da
  última; os dos bens vêm do backend.
- `frontend/lib/reports/income-tax.ts`: rótulos e a divisão das vendas.
- Testes: `backend/tests/reports/test_income_tax.py`,
  `backend/tests/reports/test_tax_assets.py` e
  `frontend/tests/reports/income-tax.test.mjs`.
