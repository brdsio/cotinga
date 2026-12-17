# Fontes de fundos e previdência

Tudo vem dos dados abertos da CVM (`https://dados.cvm.gov.br/dados`). As
regras gerais de atualização estão em
[Dados de mercado](../dados-de-mercado.md); o que se faz com as cotas, em
[Fundos e previdência](../classes/fundos-e-previdencia.md).

A chave de uma série de cotas é o CNPJ da classe, seguido do código da
subclasse quando há (`CNPJ-SUBCLASSE`).

## Cadastro

| Arquivo | Conteúdo |
|---|---|
| `/FI/CAD/DADOS/registro_fundo_classe.zip` | fundos, classes e subclasses da RCVM 175 |
| `/FI/CAD/DADOS/cad_fi.csv` | fundos da ICVM 555, a maioria já cancelada |

São unidos num só `registry.parquet`, pedido de novo após 12 horas. Regras da
união:

- Da RCVM 175 entram só as classes de fundos financeiros (FIF).
- Quando o CNPJ está nos dois arquivos, vale o da RCVM 175.
- Um fundo adaptado e depois cancelado some das classes; é recuperado pela
  linha do próprio fundo.
- Ficam de fora os tipos que não têm informe diário (FIDC, FII, Fiagro e
  outros) e os cancelados antes de 2000. Os FIPs vêm de [outro
  arquivo](#fips).
- É previdência o que a subclasse declara, o que a ANBIMA classifica assim ou
  o que o nome indica (PREV, PGBL, VGBL, FIE...).
- A tabela de imposto, ações ou longo prazo, sai da classificação da CVM ou
  da ANBIMA; sem nenhuma das duas, do nome.

Se só o arquivo da ICVM 555 falha, o cadastro é montado sem ele. Se o da RCVM
175 falha, fica a cópia anterior. Na busca, sem cópia nenhuma, a tela recebe
"ainda não pronto" e o download começa em segundo plano.

A busca compara sem acento nem caixa, por todas as palavras digitadas ou pelos
primeiros dígitos do CNPJ (8 ou mais). Os fundos em funcionamento vêm antes.
O nome exibido é uma forma abreviada do nome oficial
(`backend/app/sources/fund_names.py`).

## Cotas diárias

| Período | Arquivo |
|---|---|
| desde 2021 | `/FI/DOC/INF_DIARIO/DADOS/inf_diario_fi_AAAAMM.zip`, um por mês |
| 2000 a 2020 | `/FI/DOC/INF_DIARIO/DADOS/HIST/inf_diario_fi_AAAA.zip`, um por ano |

De cada arquivo ficam CNPJ, subclasse, dia e cota. Saem as linhas repetidas e
as de cota zero ou ilegível. O `ETag` é guardado: quando nada mudou, a CVM
responde 304 e só a idade da cópia é renovada.

### Quando um período é baixado de novo

A CVM refaz os últimos doze meses todos os dias.

| Período | Regra |
|---|---|
| Mês corrente e o anterior | cópia com mais de 12 horas |
| Mês do pregão da rodada, sem esse dia | cópia com mais de 1 hora |
| Outros meses ainda abertos | cópia com mais de 7 dias |
| Mês com mais de doze meses, ou ano até 2020 | definitivo, se copiado depois de fechar |

Na rodada, os preços novos vêm primeiro: baixam-se os meses que podem ter dias
faltando, do último no cache até hoje. Um mês já copiado depois de terminado
só muda por correção, e fica para o fim da rodada.

Na virada do mês, a CVM publica o arquivo novo vazio ou nem o publica. Nesse
caso o mês anterior é conferido de novo, porque os últimos dias dele ainda
estão chegando. Um mês recente que respondeu 404 só volta a ser pedido na
rodada seguinte.

Os meses anteriores à primeira rodada são baixados quando a sincronização de
um fundo precisa deles.

### Que cota vale

- **Subclasse criada dentro de uma classe**: usa as cotas da classe até a
  véspera da sua primeira cota própria. Os níveis podem não continuar um do
  outro.
- **Cota de um dia**: a do dia ou a última dos 7 dias anteriores.
- **Na sincronização**: de 10 dias antes da primeira aplicação até hoje.

Com a CVM fora do ar, a cópia do período serve. Sem cópia, a sincronização do
fundo termina em erro e os preços já gravados ficam.

## Prazos de resgate

`/FI/DOC/EXTRATO/DADOS/extrato_fi_AAAA.csv`, o extrato anual de informações.
Baixam-se o ano corrente e o anterior, uma vez por semana; um 404 no ano novo
é ignorado. Vale o extrato mais recente de cada fundo, e a subclasse usa o da
classe.

Guardam-se os dias até a conversão e até o pagamento, ambos contados do
pedido, e se são úteis ou corridos. Quando o pagamento informado é menor que a
conversão, ele é lido como prazo depois da conversão e somado a ela. Prazos
acima de 3.650 dias são tratados como erro de digitação.

Muitos fundos não têm extrato. O prazo que o investidor informa prevalece
sobre o da CVM.

## FIPs

Fundos de participações não têm informe diário. A cota vem de:

| Anos | Arquivo |
|---|---|
| desde 2024 | `/FIP/DOC/INF_QUADRIMESTRAL/DADOS/inf_quadrimestral_fip_AAAA.csv` |
| 2010 a 2023 | `/FIP/DOC/INF_TRIMESTRAL/DADOS/inf_trimestral_fip_AAAA.csv` |

A rodada cuida dos anos desde 2024, cada um pedido de novo após 1 dia, com
`ETag`. Os trimestrais só são baixados quando uma operação precisa deles, e
pedidos de novo após 7 dias. Um 404 volta a ser tentado após 1 hora. Com a CVM
fora do ar, vale a cópia.

- Cotas zeradas ou negativas são descartadas. Se o mesmo informe é entregue
  duas vezes, vale a última linha.
- Um fundo com mais de uma classe de cotas na mesma data vira uma série por
  classe. O CNPJ sozinho designa a primeira delas.
- Sem informe há mais de 400 dias, o fundo deixa de aparecer como em
  funcionamento.

A cota vale até o informe seguinte. Na sincronização ela é repetida nos dias
do CDI e, depois do último deles, nos pregões da B3. Antes do primeiro
informe, vale a cota registrada nas próprias operações.

## No código

- `backend/app/sources/cvm_funds.py`: cadastro, cotas e prazos.
- `backend/app/sources/cvm_fip.py`: FIPs.
- `backend/app/funds/sync.py`: grava as cotas no banco.
- Testes: `backend/tests/funds/` e `backend/tests/sources/test_cvm_fip.py`.
