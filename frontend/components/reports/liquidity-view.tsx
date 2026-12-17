"use client"

import { Fragment, useEffect, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { AlertTriangle } from "lucide-react"
import { Money, Percent } from "@/components/shared/figure"
import { useInvestmentNavigation } from "@/components/shell/investment-navigation"
import { PageHeader } from "@/components/shared/page-header"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import {
  PositionNameCell,
  groupRowProps,
} from "@/components/investments/positions-data-table"
import { RedemptionTermsDialog } from "@/components/reports/redemption-terms-dialog"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty"
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import type {
  Liquidity,
  LiquidityBucket,
  LiquidityItem,
  PortfolioItem,
} from "@/lib/api"
import { investmentPath } from "@/lib/asset-routes"
import { useChosenPortfolio } from "@/hooks/use-chosen-portfolio"
import { historyDate } from "@/lib/investments/history"
import { investmentPercent } from "@/lib/investments/format"
import {
  MARK_WIDTH,
  PHONE_MARK_WIDTH,
  liquidityBar,
} from "@/lib/reports/liquidity-bar"
import { cn } from "@/lib/utils"

const CURRENCY = "BRL"

const BUCKETS: { key: LiquidityBucket; label: string }[] = [
  { key: "d1", label: "Até D+1" },
  { key: "d5", label: "De D+2 a D+5" },
  { key: "m1", label: "De D+6 a 30 dias" },
  { key: "m3", label: "De 31 a 90 dias" },
  { key: "m6", label: "De 91 a 180 dias" },
  { key: "y1", label: "De 181 dias a 1 ano" },
  { key: "y5", label: "De 1 a 5 anos" },
  { key: "later", label: "Mais de 5 anos" },
  { key: "closed", label: "Sem resgate" },
  { key: "unknown", label: "Prazo não informado" },
]

// The cuts the bar marks, summing every bucket up to the one named.
const MARKS: { key: LiquidityBucket; label: string }[] = [
  { key: "d1", label: "Até D+1" },
  { key: "m1", label: "Até 30 dias" },
  { key: "y1", label: "Até 1 ano" },
]
// Not terms: money without a date, apart on the bar and out of the sums.
const UNDATED: readonly LiquidityBucket[] = ["closed", "unknown"]
const TIMED = BUCKETS.filter((bucket) => !UNDATED.includes(bucket.key))

function bucketLabel(key: LiquidityBucket) {
  return BUCKETS.find((bucket) => bucket.key === key)?.label ?? key
}

// Under the bar, where a narrow bucket has no room for the table's name.
const SHORT: Record<LiquidityBucket, string> = {
  d1: "D+1",
  d5: "D+2 a 5",
  m1: "6 a 30 d",
  m3: "31 a 90 d",
  m6: "91 a 180 d",
  y1: "181 d a 1 a",
  y5: "1 a 5 a",
  later: "+5 a",
  closed: "Sem resgate",
  unknown: "Sem prazo",
}

/** From the strongest tone (money soonest) to the faintest: a labeled
 *  scale, the only gradient the design allows. */
function tone(key: LiquidityBucket) {
  const index = TIMED.findIndex((bucket) => bucket.key === key)
  const strong = Math.round(100 - (index * 100) / (TIMED.length - 1))
  return `color-mix(in oklab, var(--chart-4) ${strong}%, var(--chart-1))`
}

/** The portfolio as one bar of buckets in time order, with ticks where
 *  the money "Até D+1", "Até 30 dias" and "Até 1 ano" ends. "Sem resgate"
 *  and "Prazo não informado" close it apart, outlined: they are not terms. */
function LiquidityBar({ data }: { data: Liquidity }) {
  const bar = (markWidth: number) =>
    liquidityBar(
      TIMED.map((bucket) => bucket.key),
      data.buckets,
      data.total,
      MARKS.map((mark) => mark.key),
      markWidth
    )
  const { segments, marks } = bar(MARK_WIDTH)
  // A phone's bar keeps only the marks that fit it.
  const phoneMarks = bar(PHONE_MARK_WIDTH).marks
  const undated = UNDATED.map((key) => ({
    key,
    share: share(
      data.buckets.find((bucket) => bucket.key === key)?.value ?? 0,
      data.total
    ),
  })).filter((part) => part.share > 0)
  const markLabel = (key: LiquidityBucket) =>
    MARKS.find((mark) => mark.key === key)?.label ?? key
  const markAt = (index: number) => marks.find((mark) => mark.at === index)
  const phoneMarkAt = (index: number) =>
    phoneMarks.find((mark) => mark.at === index)
  /** Shown on a desktop, on a phone, or on both. */
  const screens = (desktop: boolean, phone: boolean) =>
    desktop && phone ? "" : desktop ? "hidden sm:block" : "sm:hidden"
  const percent = (ratio: number) => investmentPercent(ratio, 1, false)
  const description = [
    ...marks.map(
      (mark) => `${markLabel(mark.key)}: ${percent(mark.cumulative)}`
    ),
    ...segments.map(
      (segment) => `${bucketLabel(segment.key)} ${percent(segment.share)}`
    ),
    ...undated.map((part) => `${bucketLabel(part.key)} ${percent(part.share)}`),
  ].join("; ")
  const width = (ratio: number) => ({ width: `${ratio * 100}%` })
  const parts = [
    ...segments.map((segment) => ({ ...segment, undated: false })),
    ...undated.map((part) => ({
      ...part,
      cumulative: 1,
      labeled: part.share >= 0.05,
      undated: true,
    })),
  ]
  return (
    <figure className="mb-4 grid min-w-0 gap-2">
      <div aria-hidden className="flex h-10 gap-0.5 text-sm">
        {parts.map((part, index) => {
          const desktop = part.undated ? undefined : markAt(index)
          const phone = part.undated ? undefined : phoneMarkAt(index)
          return (
            <div
              key={part.key}
              style={width(part.share)}
              className={cn("relative min-w-0", part.undated && "ml-1.5")}
            >
              {[
                desktop && { mark: desktop, on: "hidden sm:block" },
                phone && { mark: phone, on: "sm:hidden" },
              ].map((entry) =>
                entry ? (
                  <div
                    key={entry.on}
                    className={cn(
                      "absolute bottom-0 leading-tight whitespace-nowrap",
                      entry.on,
                      entry.mark.align === "end"
                        ? "right-0 pr-1.5 text-right"
                        : "left-full pl-1.5"
                    )}
                  >
                    <span className="block font-medium">
                      {markLabel(entry.mark.key)}
                    </span>
                    <span className="text-muted-foreground tabular-nums">
                      <Percent ratio={entry.mark.cumulative} signed={false} />
                      <span className="hidden sm:inline">
                        {" · "}
                        <Money
                          value={upTo(data, entry.mark.key)}
                          currency={CURRENCY}
                        />
                      </span>
                    </span>
                  </div>
                ) : null
              )}
            </div>
          )
        })}
      </div>
      <div role="img" aria-label={description} className="flex h-7 gap-0.5">
        {parts.map((part, index) => (
          <Tooltip key={part.key}>
            <TooltipTrigger
              render={
                <div
                  style={
                    part.undated
                      ? width(part.share)
                      : { ...width(part.share), background: tone(part.key) }
                  }
                  className={cn(
                    "relative h-full",
                    part.undated &&
                      "ml-1.5 bg-muted ring-1 ring-dialog-border ring-inset"
                  )}
                />
              }
            >
              {!part.undated && (markAt(index) || phoneMarkAt(index)) ? (
                <span
                  className={cn(
                    "absolute -top-2.5 -right-px -bottom-1 border-l-[1.5px] border-foreground",
                    screens(!!markAt(index), !!phoneMarkAt(index))
                  )}
                />
              ) : null}
            </TooltipTrigger>
            <TooltipContent>
              {bucketLabel(part.key)} ·{" "}
              <Percent ratio={part.share} signed={false} />
              {part.undated ? null : (
                <>
                  {" · "}
                  <Percent ratio={part.cumulative} signed={false} /> acumulado
                </>
              )}
            </TooltipContent>
          </Tooltip>
        ))}
      </div>
      {/* No room on a phone: the hint and the table name the buckets. */}
      <div aria-hidden className="hidden gap-0.5 text-sm sm:flex">
        {parts.map((part) => (
          <div
            key={part.key}
            style={width(part.share)}
            className={cn("min-w-0 pr-1.5", part.undated && "ml-1.5")}
          >
            {part.labeled ? (
              <>
                {SHORT[part.key]}
                <span className="block text-muted-foreground tabular-nums">
                  <Percent ratio={part.share} signed={false} />
                </span>
              </>
            ) : null}
          </div>
        ))}
      </div>
    </figure>
  )
}

/** Liquidity is not per CPF: "Todos" sums every portfolio, as in the
 *  investments list. */
function usePortfolioSwitcher(
  portfolioId: number | null,
  portfolios: PortfolioItem[]
) {
  const router = useRouter()
  const { setWallet, setParent, setScope } = useInvestmentNavigation()
  useEffect(() => {
    setParent([])
    setScope({ portfolioId: portfolioId ?? undefined, section: "open" })
  }, [portfolioId, setParent, setScope])
  useEffect(() => {
    if (portfolios.length < 2) return
    setWallet({
      options: [
        { value: "all", label: "Todos" },
        ...portfolios.map((item) => ({
          value: String(item.id),
          label: item.name,
        })),
      ],
      selected: portfolioId ? String(portfolioId) : "all",
      onSelect: (value) =>
        router.push(
          value === "all" ? "/liquidity" : `/liquidity?portfolio_id=${value}`
        ),
    })
    return () => setWallet(null)
  }, [portfolioId, portfolios, router, setWallet])
}

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`
}

function share(value: string | number, total: string) {
  return Number(total) > 0 ? Number(value) / Number(total) : 0
}

/** The value of the buckets up to ``last``, in the order above. */
function upTo(data: Liquidity, last: LiquidityBucket) {
  const keys = BUCKETS.slice(
    0,
    BUCKETS.findIndex((bucket) => bucket.key === last) + 1
  ).map((bucket) => bucket.key)
  return data.buckets
    .filter((bucket) => keys.includes(bucket.key))
    .reduce((sum, bucket) => sum + Number(bucket.value), 0)
}

/** "D+2 úteis", "Liquidez diária", "No vencimento"... */
function termLabel(item: LiquidityItem) {
  switch (item.rule) {
    case "settlement":
      return `D+${item.days} ${item.business_days ? "úteis" : "corridos"}`
    case "daily":
      return "Liquidez diária"
    case "maturity":
      return "No vencimento"
    case "lockup":
      return `Carência até ${historyDate(item.unlocks_on)}`
    case "closed":
      return "Encerramento previsto"
    case "missing_terms":
      return "Não informado"
    default:
      return "Vencimento não informado"
  }
}

/** A member's term and date, on the second line under its name. */
function termDetail(item: LiquidityItem) {
  if (item.rule === "closed" && !item.available_on)
    return item.closes_on
      ? `Fundo fechado · o encerramento previsto, ${historyDate(item.closes_on)}, já passou`
      : "Fundo fechado, sem data de encerramento"
  if (!item.available_on) return "Prazo não informado"
  return `${termLabel(item)} · disponível em ${historyDate(item.available_on)}`
}

/** The terms, each opening into its investments: how much comes in and
 *  when on the term's row, what on the rows under it. */
function BucketTable({
  data,
  onEditTerms,
}: {
  data: Liquidity
  onEditTerms: (item: LiquidityItem) => void
}) {
  const chosen = useChosenPortfolio()
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())
  const toggle = (key: string) =>
    setExpanded((current) => {
      const next = new Set(current)
      if (!next.delete(key)) next.add(key)
      return next
    })
  const values = new Map(
    data.buckets.map((bucket) => [bucket.key, Number(bucket.value)])
  )
  // Only the terms with money in them.
  const shown = BUCKETS.filter((bucket) => (values.get(bucket.key) ?? 0) > 0)
  // What has come in by the end of each term.
  const reached = shown.map((_, index) =>
    shown
      .slice(0, index + 1)
      .reduce((sum, bucket) => sum + values.get(bucket.key)!, 0)
  )
  return (
    <Table className="min-w-2xl table-fixed [&_td]:px-3 [&_th]:px-3">
      <TableCaption className="sr-only">
        Valor bruto que vira dinheiro em cada prazo, se pedido hoje, e os
        investimentos de cada prazo
      </TableCaption>
      <colgroup>
        <col style={{ width: "60%" }} />
        <col style={{ width: "20%" }} />
        <col style={{ width: "20%" }} />
      </colgroup>
      <TableHeader>
        <TableRow>
          <TableHead scope="col">Prazo</TableHead>
          <TableHead scope="col" className="text-right">
            Valor bruto
          </TableHead>
          <TableHead scope="col" className="text-right">
            Parte do total
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {shown.map((bucket, index) => {
          const value = values.get(bucket.key)!
          const members = data.items.filter(
            (item) => item.bucket === bucket.key
          )
          const open = expanded.has(bucket.key)
          const display = {
            kind: "group" as const,
            count: members.length,
            expanded: open,
            onToggle: () => toggle(bucket.key),
          }
          return (
            <Fragment key={bucket.key}>
              <TableRow {...groupRowProps(display, "")}>
                <PositionNameCell
                  href=""
                  label={bucket.label}
                  display={display}
                />
                <TableCell className="text-right tabular-nums">
                  <Money value={value} currency={CURRENCY} />
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  <Percent ratio={share(value, data.total)} signed={false} />
                  {/* What has come in by the end of this term. */}
                  <span className="block text-sm text-muted-foreground">
                    {UNDATED.includes(bucket.key) ? (
                      <>
                        <span aria-hidden="true">—</span>
                        <span className="sr-only">
                          Sem data, fora do acumulado
                        </span>
                      </>
                    ) : (
                      <>
                        <Percent
                          ratio={share(reached[index], data.total)}
                          signed={false}
                        />{" "}
                        acumulado
                      </>
                    )}
                  </span>
                </TableCell>
              </TableRow>
              {open
                ? members.map((item, index) => (
                    <TableRow key={`${item.instrument_id}-${index}`}>
                      <TableHead
                        scope="row"
                        className="h-auto py-2 align-middle whitespace-normal"
                      >
                        <span className="ml-4 inline-block">
                          <Link
                            href={investmentPath(item, chosen)}
                            aria-label={`Ver detalhes de ${item.name}`}
                            className="rounded-sm outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                          >
                            {item.name}
                          </Link>
                          <span className="block text-sm font-normal text-muted-foreground">
                            {termDetail(item)}
                            {item.terms_source === "user" ? (
                              <>
                                {" · "}
                                <Button
                                  variant="link"
                                  className="h-auto p-0 align-baseline"
                                  aria-label={`Alterar prazo de ${item.name}`}
                                  onClick={() => onEditTerms(item)}
                                >
                                  Alterar prazo
                                </Button>
                              </>
                            ) : null}
                          </span>
                        </span>
                      </TableHead>
                      <TableCell className="text-right tabular-nums">
                        <Money value={item.value} currency={CURRENCY} />
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        <Percent
                          ratio={share(item.value, data.total)}
                          signed={false}
                        />
                      </TableCell>
                    </TableRow>
                  ))
                : null}
            </Fragment>
          )
        })}
      </TableBody>
      <TableFooter>
        <TableRow>
          <TableHead scope="row">Total</TableHead>
          <TableCell className="text-right tabular-nums">
            <Money value={data.total} currency={CURRENCY} />
          </TableCell>
          <TableCell className="text-right tabular-nums">
            <Percent ratio={1} signed={false} />
          </TableCell>
        </TableRow>
      </TableFooter>
    </Table>
  )
}

function Method() {
  return (
    <details className="text-sm">
      <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
        Sobre o cálculo
      </summary>
      <ul className="mt-3 grid list-disc gap-2 pl-5 text-muted-foreground">
        <li>
          Cada data é a do dinheiro na conta se a venda ou o resgate for pedido
          hoje. Pedido num fim de semana ou feriado conta a partir do dia útil
          seguinte.
        </li>
        <li>
          Ações, FII, ETF e BDR: a venda liquida em D+2, dias de pregão da B3.
        </li>
        <li>
          Tesouro Direto: a venda pedida até as 13h cai no mesmo dia útil e,
          depois disso, no seguinte; o cálculo usa D+1. Educa+ e Renda+ não
          podem ser vendidos nos 60 dias depois de cada compra: os títulos em
          carência aparecem numa linha própria, com o fim da carência.
        </li>
        <li>
          Fundos e previdência: o prazo de pagamento do resgate, contado do
          pedido, em dias úteis ou corridos. Vale o prazo que você informou; sem
          ele, o do cadastro da CVM. Um fundo fechado não tem resgate: conta a
          data prevista de encerramento, se você a informou.
        </li>
        <li>
          CDB, LCI, LCA e outras emissões bancárias: no mesmo dia com liquidez
          diária; sem ela, no vencimento. Debêntures, CRI e CRA: no vencimento.
          Carência e venda antes do vencimento não entram no cálculo.
        </li>
        <li>
          Os valores são brutos, como em Investimentos: o IR retido no resgate
          ou pago por DARF não sai deles. Vendas a descoberto não entram.
        </li>
      </ul>
    </details>
  )
}

export function LiquidityView({
  data,
  portfolios,
}: {
  data: Liquidity
  portfolios: PortfolioItem[]
}) {
  usePortfolioSwitcher(data.portfolio_id ?? null, portfolios)
  const missing = data.items.filter((item) => item.rule === "missing_terms")
  const empty = data.items.length === 0
  const week = upTo(data, "d5")
  const [saved, setSaved] = useState("")
  const router = useRouter()
  const [editing, setEditing] = useState(false)
  // The funds stay while the dialog plays its closing animation.
  const [funds, setFunds] = useState<LiquidityItem[]>([])
  const editTerms = (items: LiquidityItem[]) => {
    setFunds(items)
    setEditing(true)
  }
  return (
    <div className="grid min-w-0 gap-8">
      <PageHeader
        title="Quando o dinheiro chega"
        description={
          empty ? (
            "Quando cada investimento vira dinheiro, se pedido hoje."
          ) : (
            <>
              <Percent ratio={share(week, data.total)} signed={false} /> da
              carteira vira dinheiro em até 5 dias úteis.
            </>
          )
        }
      />
      <p role="status" className="sr-only">
        {saved}
      </p>
      {empty ? (
        <Empty className="min-h-64 border px-6 py-12">
          <EmptyHeader>
            <EmptyTitle role="heading" aria-level={2} className="text-lg">
              Nenhum investimento em carteira
            </EmptyTitle>
            <EmptyDescription>
              Os investimentos em carteira aparecem aqui, com a data em que o
              dinheiro chega se a venda ou o resgate for pedido hoje.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <>
          {missing.length > 0 ? (
            <Alert>
              <AlertTriangle aria-hidden="true" />
              <AlertDescription>
                <p>
                  {plural(missing.length, "fundo", "fundos")} sem prazo de
                  resgate:{" "}
                  <Money
                    value={missing.reduce(
                      (sum, item) => sum + Number(item.value),
                      0
                    )}
                    currency={CURRENCY}
                  />{" "}
                  sem data para virar dinheiro.{" "}
                  <Button
                    variant="link"
                    className="h-auto p-0 align-baseline"
                    onClick={() => editTerms(missing)}
                  >
                    Informar prazo
                  </Button>
                </p>
              </AlertDescription>
            </Alert>
          ) : null}
          <section
            aria-labelledby="buckets-title"
            className="grid min-w-0 gap-4"
          >
            <h2
              id="buckets-title"
              tabIndex={-1}
              className="text-lg font-medium outline-none"
            >
              Por prazo
            </h2>
            <LiquidityBar data={data} />
            <BucketTable
              data={data}
              onEditTerms={(item) => editTerms([item])}
            />
          </section>
          <RedemptionTermsDialog
            open={editing}
            funds={funds}
            onClose={() => setEditing(false)}
            onSaved={(item) => {
              setEditing(false)
              setSaved(`Prazo de resgate de ${item.name} salvo.`)
              router.refresh()
            }}
            savedFocus={() => document.getElementById("buckets-title")}
          />

          <Method />
        </>
      )}
    </div>
  )
}
