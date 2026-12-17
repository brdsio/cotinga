# Interface

Como as telas do Cotinga se desenham. Esta página reúne os padrões que o
código repete e diz qual componente implementa cada um. Use o componente;
não refaça o padrão à mão. O que cada tela mostra está nas páginas de
`docs/telas`; como o código se organiza, no
[README do frontend](../frontend/README.md).

## Princípios

- A tela lê como um relatório, não como um painel: títulos em serifa,
  tabelas com filetes, números alinhados, sem cartões em volta dos blocos.
- A cor nunca é a única pista. Ganho e perda se distinguem pelo sinal, não
  por verde e vermelho; linhas de gráfico, pelo tracejado.
- A tela não pula: o que ainda carrega já ocupa o seu lugar.

## Cores

Os tokens ficam em `frontend/app/globals.css`, um conjunto por tema. A
paleta foi pensada para daltonismo e astigmatismo: fundo e texto não usam
branco nem preto puros, que ofuscam. Só há uma cor de marca; o resto são
tons neutros e quentes.

| Token | Claro | Escuro | Uso |
| --- | --- | --- | --- |
| `background`, `card` | `#f6f1e6` | `#2e2a25` | Área principal |
| `foreground` | `#2a2621` | `#ece5d7` | Texto |
| `muted`, `secondary` | `#ece5d6` | `#38342e` | Fundo discreto, linha sob o ponteiro |
| `muted-foreground` | `#6a6357` | `#b0a798` | Texto secundário |
| `popover` | `#f6f1e6` | `#38342e` | Diálogos, menus e dicas de gráfico |
| `primary`, `ring` | `#0b6b80` | `#74c6d1` | Marca: ação principal, foco, item ativo |
| `destructive` | `#b3322b` | `#f2877e` | Erro e exclusão |
| `border` | `#e0d7c5` | `#47413a` | Filetes |
| `overlay` | `#e3dac7` | `#1c1a17` | Véu atrás do diálogo |
| `sidebar` | `#e9e1cf` | `#26231f` | Menu lateral |

- Nenhum componente de tela escreve cor em hexadecimal nem usa a paleta do
  Tailwind: sempre o token (`text-muted-foreground`, `bg-primary`).
- O texto tem contraste de pelo menos 4,5:1 com o fundo. Ao mudar um token,
  confira os pares em que ele entra. O mais justo é o texto secundário
  sobre o menu claro (4,56:1).
- `chart-1` a `chart-4` são quatro tons neutros e `chart-5` é a cor da
  marca, reservada à série que importa e aos marcadores dela.

## Tipografia

| Fonte | Onde |
| --- | --- |
| Source Serif 4 (`font-heading`) | `h1`, `h2`, título de diálogo e os números do resumo |
| IBM Plex Sans (`font-sans`) | Todo o resto |
| IBM Plex Mono (`font-mono`) | Comandos a copiar |

- O título da página usa `text-3xl`; o de seção, `text-lg font-medium`; o
  corpo, `text-sm`. A linha secundária tem o tamanho do corpo e muda só de
  cor: `text-sm text-muted-foreground`.
- Os números de tabela têm largura fixa (`tabular-nums`).

## Estrutura da página

Cada página ocupa no máximo `max-w-6xl`, centrada, com as seções separadas
por `gap-8`. A ordem costuma ser cabeçalho, faixa de resumo, avisos, tabela
ou gráfico e, no fim, "Sobre o cálculo".

| Padrão | Componente |
| --- | --- |
| Título, descrição e ação principal à direita | `components/shared/page-header.tsx` |
| Faixa de números, sem cartões, de 1 a 4 colunas | `components/shared/metric-grid.tsx` |
| Método e fontes num `<details>` fechado | "Sobre o cálculo", em cada tela |

- A aba aberta (`components/ui/tabs.tsx`) fica no endereço, em `?view=`, por
  `hooks/use-view-param.ts`; a primeira é a padrão e não aparece nele.
  Portfólio, ordem da lista e ano também ficam no endereço.

## Números, datas e nomes

Toda quantia passa por `components/shared/figure.tsx` ou pelo hook
`useMoney()`, de `components/shell/hidden-values.tsx`. É o que faz o botão de
[ocultar valores](telas/conta-e-navegacao.md#ocultar-valores) valer em todo
lugar: formatar direto por `lib/investments/format.ts` mostraria o valor
oculto.

| Dado | Como aparece | Componente |
| --- | --- | --- |
| Dinheiro | "R$ 1.234,56", com símbolo e centavos em tom secundário | `Money`, `MoneyText` |
| Ganho ou perda | Com sinal, inclusive o + | `Change` |
| Resultado que se decompõe | Dica com valorização, proventos e imposto | `ResultChange` |
| Percentual | Uma casa; as duas ficam na dica e no leitor de tela | `Percent` |
| Quantidade | Até 8 casas, sem zeros à direita | `quantityFormat` |
| Data | dd/mm/aaaa | `historyDate` |

- O negativo usa o sinal tipográfico (−). Preço unitário abaixo de um real
  mostra as casas que tiver, até oito.
- Valor que a API não tem é "Indisponível", nunca zero. O que não se aplica
  é um travessão escondido do leitor de tela, com o motivo em `sr-only`
  ("Nada recebido").

## Tabelas

A base é `components/ui/table.tsx`: filete grosso em cima, cabeçalho em
maiúsculas pequenas, linhas finas, total no rodapé sob um filete mais forte.

- A primeira coluna é o nome da linha, à esquerda, em `<th scope="row">`. Os
  números vão à direita.
- O valor secundário fica sob o principal, na mesma célula.
- O total fica em `TableFooter`. Coluna sem total diz "Sem total" só para o
  leitor de tela.
- Toda tabela tem legenda (`TableCaption`), em geral `sr-only`, e rola
  dentro da própria caixa em tela estreita.
- Ordenar: `components/shared/sortable-head.tsx`. Paginar, só com mais de
  uma página: `components/shared/table-pagination.tsx`.
- Linha que abre outras (grupo, classe): clicar em qualquer ponto abre, mas
  quem tem `aria-expanded` e recebe o teclado é o botão do nome.

As ações de uma linha ficam num menu de três pontos à direita, com nome
próprio para o leitor de tela (`lib/investments/action-names.ts`).

## Formulários

Os formulários de operação se montam com `hooks/use-movement-form.ts`
(portfólio, plataforma, validação e gravação) e
`components/shared/movement-form-fields.tsx` (campos comuns e rodapé).

- A ordem dos campos é a mesma em toda classe, na entrada e na saída: o
  ativo, a data, o preço (ou cota), a quantidade ou o valor, os custos e
  impostos e, por fim, o portfólio e a plataforma. Na saída, a plataforma
  onde o ativo está vem logo abaixo dele, porque define o que há para vender.
- O rótulo fica acima do campo; o placeholder é só exemplo. A ajuda vai
  abaixo, em texto secundário, ligada por `aria-describedby`.
- Nos formulários de operação o botão de enviar fica ativo. Ao clicar, todo
  campo com problema diz o seu de uma vez, logo abaixo dele, e o primeiro
  recebe o foco. Corrigir o campo apaga o aviso.
- As mensagens desses formulários são nossas, em português, e não as do
  navegador (`lib/shared/field-errors.ts`). A recusa do servidor vai para o
  campo correspondente; a que não é de campo algum aparece antes do rodapé.
- Durante o envio os botões travam e o texto vira gerúndio: "Salvando…",
  "Registrando…". Se o servidor recusa, o foco volta para onde estava.

| Campo | Componente |
| --- | --- |
| Texto e número com erro | `FieldInput`, em `components/shared/field-input.tsx` |
| Data | `components/shared/trade-date-picker.tsx` |
| Escolha numa lista curta | `components/ui/select.tsx` |
| Escolha com busca e "Adicionar" | `SearchSelect`, em `components/listed/movement-form.tsx` |
| Busca de ativo no servidor | `components/ui/combobox.tsx`, com `hooks/use-debounced-lookup.ts` |

A data se digita como dd/mm/aaaa ou se escolhe no calendário. Cada
formulário diz que dias o campo aceita: os de pregão da B3 (o padrão), os
úteis bancários (títulos bancários e crédito privado) ou qualquer um
(vencimentos e FIP). O motivo da recusa aparece depois de meio segundo sem
digitação. Uma data incompleta conta como vazia.

## Diálogos

A base é `components/ui/dialog.tsx`. O véu usa a cor `overlay`; o rodapé tem
fundo discreto, com "Cancelar" antes da ação. No celular eles se empilham,
com a ação em cima.

- O botão diz o que faz: "Registrar compra", "Excluir operação".
- O foco entra no primeiro campo que importa (o ativo, não as abas) e volta,
  ao fechar, ao botão que abriu o diálogo. Enquanto grava, ele não fecha.
- Excluir pede confirmação num `alertdialog` com o foco em "Cancelar", sem
  o X no canto: `DeleteMovementDialog`, em
  `components/investments/instrument-details.tsx`.

## Avisos

| Situação | Como avisar |
| --- | --- |
| Erro de um campo | Abaixo dele, em `destructive` |
| Erro do formulário ou da tela | Parágrafo `role="alert"`, em `destructive` |
| Algo que pede atenção | `Alert`: ícone, uma frase e, se couber, um link |
| Gravou e o diálogo fechou | Região `role="status"`, só para o leitor de tela |
| Atualização em andamento | Linha discreta ao lado do título, que abre a fila |

`Alert` é `components/ui/alert.tsx`; a linha de atualização, na carteira, é
`components/investments/portfolio-activity.tsx`.

## Gráficos

As séries no tempo usam Recharts dentro de `ChartContainer`
(`components/ui/chart.tsx`). As barras de composição de alocação, liquidez e
garantias são HTML simples.

- A série principal usa `chart-5`, contínua, 2 px. Os índices de comparação
  são neutros e se distinguem pelo tracejado, definido em
  `lib/reports/benchmarks.ts`.
- Só linhas de grade horizontais; eixos sem traço; sem animação. Falta de
  dado interrompe a linha.
- A legenda, sob o gráfico, repete o tracejado. Ela e o menu "Indicadores"
  estão em `components/shared/benchmark-toggles.tsx`.
- Compra é um triângulo para cima, venda um para baixo, provento um cifrão,
  evento societário um losango
  (`components/investments/event-marker.tsx`). Os marcadores recebem foco
  pelo teclado e Esc fecha a dica.
- O nome do gráfico diz o que é e o período; um texto `sr-only` o resume.
- "Ver dados" (`components/shared/chart-data.tsx`) abre os mesmos números em
  tabela, do mais recente ao mais antigo, 50 por página.

## Vazio, carregando e erro

- **Vazio:** `components/ui/empty.tsx` com uma borda, um título que diz o
  que falta, uma frase e, se houver, uma só ação. Numa tabela de cadastro,
  uma linha: "Nenhum portfólio cadastrado."
- **Carregando:** esqueletos no formato do que vem, com o texto do que
  carrega em `sr-only` (`components/investments/loading.tsx`).
- **Erro:** diz o que não deu certo e oferece "Tentar novamente".

## Acessibilidade

- Nas telas com menu, o primeiro Tab oferece "Pular para o conteúdo
  principal".
- Foco sempre visível, na cor `ring`. Ícone decorativo leva `aria-hidden`;
  botão só de ícone tem nome. Cada página tem título próprio e um `h1`.
- Com movimento reduzido no sistema, animações e transições ficam
  instantâneas (`frontend/app/globals.css`). Não são removidas, porque os
  diálogos dependem do fim delas para sair da tela.

## Textos

- Português do Brasil, frases curtas, na voz de quem explica: "Você vendeu
  tudo o que tinha."
- Só a inicial da frase em maiúscula em títulos, botões e itens de menu.
- A mensagem de erro diz o que há de errado ou o que fazer: "Use um valor
  maior que zero.", "Não houve pregão na B3 em 25/12/2025."
