# Garantias

A tela `/guarantees` mostra quanto da renda fixa privada está coberto pelo FGC
ou pelo FGCoop, quanto passa dos limites e quanto não tem garantia.

O item aparece no menu depois da primeira operação com título bancário,
debênture, CRI ou CRA.

## Cada portfólio é um CPF

Os limites são por pessoa. Por isso a tela nunca soma portfólios: sem
`?portfolio_id=`, mostra o primeiro. É a mesma convenção do
[imposto de renda](imposto-de-renda.md). Dentro do portfólio, todas as
plataformas somam.

## A regra do FGC, como o código a aplica

| Regra | FGC | FGCoop |
| --- | --- | --- |
| Limite | R$ 250 mil por CPF | R$ 250 mil por CPF |
| Somado por | Conglomerado | Cooperativa, cada uma sozinha |
| Teto | R$ 1 milhão a cada 4 anos | Não tem |

Para cada conglomerado ou cooperativa:

```text
coberto         = o menor entre o valor e R$ 250 mil
acima do limite = valor − coberto
```

O valor inclui principal e rendimento. É bruto, na curva, antes do IR.

Entram os títulos bancários em carteira: CDB, RDB, LC, LCI, LCA e LCD. Debêntures,
CRI e CRA não têm garantia. As demais classes (bolsa, fundos, previdência e
Tesouro Direto) não aparecem na tela.

### O conglomerado

Vem do IF.data, o cadastro trimestral do Banco Central:

1. o conglomerado financeiro;
2. sem ele, o prudencial;
3. sem nenhum, a própria instituição.

Vale o último trimestre guardado. Se a instituição não está nele, o código
procura nos anteriores. Sem o cadastro, usa os dados gravados no título quando
ele foi criado. Sem esses também, a raiz do CNPJ do emissor, pelo FGC.

### Quem é do FGCoop

As instituições dos segmentos Cooperativa de Crédito, Banco Múltiplo Cooperativo
e Confederação de Serviços. O limite é de cada uma, mesmo que o cadastro indique
um conglomerado.

### Emissor em liquidação

Uma instituição liquidada sai do conglomerado depois do decreto. O FGC, porém,
paga pelo conglomerado de antes. Quando o título tem a data do decreto, o código
usa o último trimestre encerrado até ela. Assim, dois bancos do mesmo
conglomerado continuam dividindo um só limite. A tela mostra "em liquidação
desde" sob o nome.

O título para de render na data do decreto; veja
[títulos bancários](../classes/titulos-bancarios.md).

### O teto de R$ 1 milhão

O backend soma o coberto de todos os conglomerados do FGC (`fgc_covered`) e
informa o teto (`ceiling`). A tela calcula o excesso e o tira de "Coberto":

```text
acima do teto = fgc_covered − R$ 1 milhão, se positivo
```

Esse excesso aparece como uma parte própria da barra e nos totais da tabela. Não
é atribuído a um banco, porque depende de qual falharia primeiro. Um total de
R$ 250 mil em cada um de cinco bancos dá R$ 1,25 milhão dentro dos limites e
R$ 250 mil acima do teto.

O `covered` da API é a soma antes do teto e inclui o FGCoop.

## O que a tela mostra

- A conclusão: quanto passa do limite e em quantos conglomerados ou, se nada
  passa, que tudo está dentro dele. Depois, o excesso sobre o teto, se houver.
- Uma barra da renda fixa privada: coberto, acima do limite, acima do teto e
  sem garantia.
- "Por conglomerado": valor, parte do total, coberto e acima do limite. Cada
  linha abre nos seus títulos. O limite é do grupo; por isso os títulos não têm
  valor coberto próprio.
- "Sem garantia": debêntures, CRI e CRA por emissor.

As partes do total são sobre a renda fixa privada, não sobre a carteira.

O grupo sem garantia é formado pela raiz do CNPJ do emissor. Num CRI ou CRA, o
emissor é a securitizadora, não a empresa que deve.

## Limites

- Garantias já recebidas nos últimos 4 anos não são descontadas do teto. O
  aplicativo do FGC mostra o saldo do CPF.
- Conta conjunta não é tratada: cada título é considerado de um titular só.
- Só entram os títulos registrados no app.
- A data do decreto é lida do cadastro do título, mas nenhuma tela nem rota a
  grava. Sem ela, vale o conglomerado do último trimestre.
- A tela mostra a situação de hoje, sem projetar o rendimento até o vencimento.

## No código

- `backend/app/reports/guarantees.py`: limites, grupos e somas.
- `backend/app/sources/bank_issuers.py`: conglomerado, segmento e trimestre.
- `backend/app/routers/reports.py`: `GET /api/guarantees`.
- `frontend/components/reports/guarantees-view.tsx`: a tela e o cálculo do teto.
- Testes: `backend/tests/reports/test_guarantees.py`.

Os valores dos limites são as constantes `LIMIT` e `CEILING`. O texto da tela
também cita R$ 250 mil e R$ 1 milhão: mude os dois juntos.
