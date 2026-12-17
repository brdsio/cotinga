// MoneyText (components/figure.tsx) draws a money value in spans: a smaller
// currency symbol and muted cents. The assertions read it as the plain text
// it stands for ("R$ 1.234,56"), whatever the markup around the digits.
const MONEY_MARKUP =
  /<span data-money=""[^>]*>((?:[^<]|<span[^>]*>[^<]*<\/span>)*)<\/span>/g

export const plainMoney = (html) =>
  html.replace(MONEY_MARKUP, (_, inner) => inner.replace(/<[^>]+>/g, ""))
