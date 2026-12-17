"use client"

import { useId } from "react"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useMoney } from "@/components/shell/hidden-values"
import { sumDecimals } from "@/lib/investments/position-summary"
import {
  FULL_DIGITS,
  SHORT_DIGITS,
  investmentPercent,
} from "@/lib/investments/format"

// A formatted money value: sign, currency symbol, integer part, fraction and
// whatever follows (the percentage of investmentChange). The digits may be
// the dots of hidden values. Text with no currency symbol does not match.
const MONEY = /^([+−-]?)([^\d•+−-]+?)\s*([\d.•]+)(,\d+)?(.*)$/

/**
 * A money string from `lib/investment-format` drawn with its typography: the
 * currency symbol smaller and in the secondary color, the cents in the
 * secondary color, so the eye reads the integer part first. The text stays
 * the same (copying it gives "R$ 1.234,56"); anything that is not money, such
 * as "Indisponível" or a percentage, is shown as it is.
 */
export function MoneyText({ text }: { text: string }) {
  const match = MONEY.exec(text)
  if (!match) return <>{text}</>
  const [, sign, symbol, integer, fraction, rest] = match
  return (
    <span data-money="" className="whitespace-nowrap">
      {sign}
      <span className="text-[0.78em] font-normal text-muted-foreground">
        {symbol.trim()}
      </span>
      {"\u00a0"}
      {integer}
      {fraction ? (
        <span className="text-muted-foreground">{fraction}</span>
      ) : null}
      {rest}
    </span>
  )
}

/**
 * A number shown rounded (percentages use one decimal place). The full value appears on hover
 * (`title`) and is what screen readers announce.
 */
export function Figure({ short, full }: { short: string; full: string }) {
  if (short === full) return <MoneyText text={short} />
  return (
    <span title={full}>
      <span aria-hidden="true">
        <MoneyText text={short} />
      </span>
      <span className="sr-only">{full}</span>
    </span>
  )
}

export function Money({
  value,
  currency,
  unit = false,
}: {
  value: string | number
  currency: string
  unit?: boolean
}) {
  const { investmentMoney } = useMoney()
  return (
    <Figure
      short={investmentMoney(value, currency, unit, FULL_DIGITS)}
      full={investmentMoney(value, currency, unit, FULL_DIGITS)}
    />
  )
}

export function Change({
  amount,
  currency,
}: {
  amount: string | null
  currency: string
}) {
  const { investmentChange } = useMoney()
  return (
    <Figure
      short={investmentChange(amount, null, currency, FULL_DIGITS)}
      full={investmentChange(amount, null, currency, FULL_DIGITS)}
    />
  )
}

export function Percent({
  ratio,
  signed = true,
}: {
  ratio: string | number
  signed?: boolean
}) {
  return (
    <Figure
      short={investmentPercent(ratio, SHORT_DIGITS, signed)}
      full={investmentPercent(ratio, FULL_DIGITS, signed)}
    />
  )
}

/**
 * A result (gain or loss) that, on hover or focus, splits into appreciation
 * (price change, realized or not), distributions received and, for closed
 * funds and pension plans, the taxes withheld. Funds leave distributions out
 * (`null`); listed assets leave taxes out.
 */
export function ResultChange({
  amount,
  distributions,
  taxes,
  currency,
}: {
  amount: string | null
  distributions: string | null | undefined
  taxes?: string | null
  currency: string
}) {
  const id = useId()
  const { investmentChange } = useMoney()
  if (amount == null || (distributions == null && taxes == null))
    return <Change amount={amount} currency={currency} />
  const negate = (value: string) =>
    value.startsWith("-") ? value.slice(1) : `-${value}`
  const appreciation = sumDecimals([
    amount,
    ...(distributions != null ? [negate(distributions)] : []),
    ...(taxes != null ? [taxes] : []),
  ])
  return (
    <Tooltip>
      <TooltipTrigger
        aria-describedby={id}
        render={
          <span
            tabIndex={0}
            className="cursor-default rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        }
      >
        <MoneyText text={investmentChange(amount, null, currency)} />
      </TooltipTrigger>
      <TooltipContent
        id={id}
        role="tooltip"
        className="grid gap-0.5 tabular-nums"
      >
        <span>
          Valorização: {investmentChange(appreciation, null, currency)}
        </span>
        {distributions != null ? (
          <span>
            Proventos: {investmentChange(distributions, null, currency)}
          </span>
        ) : null}
        {taxes != null ? (
          <span>
            Imposto: {investmentChange(negate(taxes), null, currency)}
          </span>
        ) : null}
      </TooltipContent>
    </Tooltip>
  )
}

/**
 * Detalhe do resultado nas faixas de resumo: o percentual e, quando há
 * proventos, o aviso de que já estão somados, para não serem contados de novo
 * ao lado do bloco "Proventos".
 */
export function resultDetail(
  ratio: string | number | null,
  distributions: string | null | undefined
) {
  const included = distributions != null && Number(distributions) !== 0
  if (ratio == null && !included) return null
  return (
    <>
      {ratio != null ? <Percent ratio={ratio} /> : null}
      {ratio != null && included ? " · " : null}
      {included ? "inclui proventos" : null}
    </>
  )
}

/** A money value in reais, or "Indisponível" when the API has none. */
export function moneyOrUnavailable(value: string | null | undefined) {
  return value == null ? "Indisponível" : <Money value={value} currency="BRL" />
}
