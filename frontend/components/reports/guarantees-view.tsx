"use client"

import { Fragment, useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import { ChevronDown } from "lucide-react"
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
import type { GuaranteeGroup, Guarantees, PortfolioItem } from "@/lib/api"
import { investmentPath } from "@/lib/asset-routes"
import { useChosenPortfolio } from "@/hooks/use-chosen-portfolio"
import { historyDate } from "@/lib/investments/history"
import { sumDecimals } from "@/lib/investments/position-summary"
import { investmentPercent } from "@/lib/investments/format"
import { cn } from "@/lib/utils"

const CURRENCY = "BRL"

/** Each portfolio is one CPF, as on the income tax pages: the breadcrumb
 *  switches between them, without "Todos" (the limit is per person). */
function usePortfolioSwitcher(
  portfolioId: number,
  portfolios: PortfolioItem[]
) {
  const router = useRouter()
  const { setWallet, setParent, setScope } = useInvestmentNavigation()
  // Coming from "Todos", the first portfolio is shown, not chosen.
  const chosen = useChosenPortfolio()
  useEffect(() => {
    setParent([])
    setScope({ portfolioId: chosen, section: "open" })
  }, [chosen, setParent, setScope])
  useEffect(() => {
    if (portfolios.length < 2) return
    setWallet({
      label: "Portfólio",
      options: portfolios.map((item) => ({
        value: String(item.id),
        label: item.name,
      })),
      selected: String(portfolioId),
      onSelect: (value) => router.push(`/guarantees?portfolio_id=${value}`),
    })
    return () => setWallet(null)
  }, [portfolioId, portfolios, router, setWallet])
}

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`
}

/** The page's conclusion: what is over the limit, or that nothing is; then
 *  where the FGC's R$ 1 milhão ceiling stands. */
function Conclusion({ data }: { data: Guarantees }) {
  return (
    <>
      <LimitConclusion data={data} /> <CeilingConclusion data={data} />
    </>
  )
}

function LimitConclusion({ data }: { data: Guarantees }) {
  const over = data.insured.filter((group) => Number(group.above) > 0)
  if (over.length > 0) {
    const cooperatives = over.some((group) => group.guarantor === "FGCoop")
    return (
      <>
        <Money value={data.above} currency={CURRENCY} /> acima do limite de R$
        250 mil em{" "}
        {cooperatives
          ? plural(over.length, "instituição", "instituições")
          : plural(over.length, "conglomerado", "conglomerados")}
        .
      </>
    )
  }
  if (data.insured.length > 0)
    return (
      <>
        Toda a renda fixa bancária está dentro do limite de R$ 250 mil por
        conglomerado.
      </>
    )
  return <>Nenhum título em carteira tem garantia do FGC.</>
}

/** What the FGC would cover past its R$ 1 milhão ceiling in four years:
 *  the sum of what each conglomerate has up to R$ 250 mil, less the
 *  ceiling. */
function overCeilingOf(data: Guarantees) {
  return Math.max(Number(data.fgc_covered) - Number(data.ceiling), 0)
}

/** The warning when the FGC's R$ 1 milhão ceiling in four years is passed:
 *  the ceiling is the CPF's, so what falls out depends on which issuers
 *  fail first. Under it, the ceiling bar says how much is used. */
function CeilingConclusion({ data }: { data: Guarantees }) {
  const over = overCeilingOf(data)
  if (!(over > 0)) return null
  return (
    <>
      Somado, o coberto pelo FGC passa{" "}
      <Money value={String(over)} currency={CURRENCY} /> do teto de R$ 1 milhão
      a cada 4 anos.
    </>
  )
}

/** What sets a group apart under its name: the guarantor and, for an
 *  issuer in liquidation, the decree. */
function groupDetail(group: GuaranteeGroup) {
  const parts: (string | null)[] = [group.guarantor]
  if (group.liquidated_on)
    parts.push(`em liquidação desde ${historyDate(group.liquidated_on)}`)
  return parts.filter(Boolean).join(" · ")
}

/** A group's toggle, as in the investments list, with its detail on a
 *  second line. */
function GroupNameCell({
  name,
  detail,
  display,
}: {
  name: string
  detail: string | null
  display: { count: number; expanded: boolean; onToggle: () => void }
}) {
  // The chevron stays with the last word when the name wraps.
  const split = name.lastIndexOf(" ")
  return (
    <TableHead
      scope="row"
      className="h-auto py-2 align-middle whitespace-normal"
    >
      <button
        type="button"
        aria-expanded={display.expanded}
        onClick={(event) => {
          // The row toggles too: once is enough.
          event.stopPropagation()
          display.onToggle()
        }}
        className="rounded-sm text-left outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
      >
        {name.slice(0, split + 1)}
        <span className="whitespace-nowrap">
          {name.slice(split + 1)}
          <span className="sr-only">
            , {plural(display.count, "título", "títulos")}
          </span>
          <ChevronDown
            aria-hidden
            className={cn(
              "ml-1 inline size-4 align-[-0.2em] text-muted-foreground transition-transform motion-reduce:transition-none",
              display.expanded && "rotate-180"
            )}
          />
        </span>
      </button>
      {detail ? (
        <span className="mt-0.5 block text-sm font-normal text-muted-foreground">
          {detail}
        </span>
      ) : null}
    </TableHead>
  )
}

function share(value: string, total: string) {
  return Number(total) > 0 ? Number(value) / Number(total) : 0
}

/** The private fixed income as one bar: what the guarantee covers, what is
 *  over the R$ 250 mil limit or the FGC's R$ 1 milhão ceiling, and what has
 *  no guarantee. */
function GuaranteeBar({ data, total }: { data: Guarantees; total: string }) {
  // R$ 300 mil in five banks is R$ 250 mil covered in each, R$ 1,25 milhão
  // in all; the FGC pays R$ 1 milhão. The rest leaves "Coberto" for "Acima
  // do teto", without saying which bank's: that depends on which fails first.
  const overCeiling = overCeilingOf(data)
  const parts = [
    {
      key: "covered",
      label: "Coberto",
      value: String(Number(data.covered) - overCeiling),
      fill: "bg-chart-4",
    },
    {
      key: "above",
      label: "Acima do limite",
      value: data.above,
      fill: "bg-chart-5",
    },
    {
      key: "ceiling",
      label: "Acima do teto",
      value: String(overCeiling),
      fill: "bg-chart-5/60",
    },
    {
      key: "unsecured",
      label: "Sem garantia",
      value: data.unsecured,
      fill: "bg-muted ring-1 ring-dialog-border ring-inset",
    },
  ]
    .map((part) => ({ ...part, share: share(part.value, total) }))
    .filter((part) => part.share > 0)
  const percent = (ratio: number) => investmentPercent(ratio, 1, false)
  const width = (ratio: number) => ({ width: `${ratio * 100}%` })
  return (
    <figure className="mb-4 grid min-w-0 gap-2">
      <div aria-hidden className="flex gap-1 text-sm">
        {parts.map((part) => (
          <div
            key={part.key}
            style={width(part.share)}
            className="min-w-0 pr-2 font-medium"
          >
            {part.share >= 0.05 ? (
              <>
                {part.label}
                <span className="block font-normal text-muted-foreground tabular-nums">
                  <Percent ratio={part.share} signed={false} />
                  <span className="hidden sm:inline">
                    {" · "}
                    <Money value={part.value} currency={CURRENCY} />
                  </span>
                </span>
              </>
            ) : null}
          </div>
        ))}
      </div>
      <div
        role="img"
        aria-label={parts
          .map((part) => `${part.label} ${percent(part.share)}`)
          .join("; ")}
        className="flex h-7 gap-1"
      >
        {parts.map((part) => (
          <Tooltip key={part.key}>
            <TooltipTrigger
              render={
                <div
                  style={width(part.share)}
                  className={cn("h-full", part.fill)}
                />
              }
            />
            <TooltipContent>
              {part.label} · <Percent ratio={part.share} signed={false} /> da
              renda fixa privada
            </TooltipContent>
          </Tooltip>
        ))}
      </div>
    </figure>
  )
}

/** Conglomerates (or issuers), each expanding into its titles. */
function GroupTable({
  caption,
  nameLabel,
  groups,
  total,
  insured,
  overCeiling = 0,
}: {
  caption: string
  nameLabel: string
  groups: GuaranteeGroup[]
  /** All the private fixed income: the base of "Parte do total". */
  total: string
  insured: boolean
  /** What the FGC would cover past its R$ 1 milhão ceiling. */
  overCeiling?: number
}) {
  const chosen = useChosenPortfolio()
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())
  const toggle = (key: string) =>
    setExpanded((current) => {
      const next = new Set(current)
      if (!next.delete(key)) next.add(key)
      return next
    })
  const value = sumDecimals(groups.map((group) => group.value))
  const covered = sumDecimals(groups.map((group) => group.covered))
  const above = sumDecimals(groups.map((group) => group.above))
  // Both tables share the widths of the first columns; without the
  // guarantee's two columns, the table is narrower instead of wider columns.
  const widths = insured ? [40, 15, 15, 15, 15] : [40, 15, 15]
  const span = widths.reduce((sum, width) => sum + width, 0)
  const table = (
    <Table className="min-w-3xl table-fixed [&_td]:px-3 [&_th]:px-3">
      <TableCaption className="sr-only">{caption}</TableCaption>
      <colgroup>
        {widths.map((width, index) => (
          <col key={index} style={{ width: `${(width / span) * 100}%` }} />
        ))}
      </colgroup>
      <TableHeader>
        <TableRow>
          <TableHead scope="col">{nameLabel}</TableHead>
          <TableHead scope="col" className="text-right">
            Valor bruto
          </TableHead>
          <TableHead scope="col" className="text-right">
            Parte do total
          </TableHead>
          {insured ? (
            <>
              <TableHead scope="col" className="text-right">
                Coberto
              </TableHead>
              <TableHead scope="col" className="text-right">
                Acima do limite
              </TableHead>
            </>
          ) : null}
        </TableRow>
      </TableHeader>
      <TableBody>
        {groups.map((group) => {
          const key = `${group.guarantor ?? "none"}:${group.key}`
          const open = expanded.has(key)
          const display = {
            kind: "group" as const,
            count: group.titles.length,
            expanded: open,
            onToggle: () => toggle(key),
          }
          const detail = insured ? groupDetail(group) : null
          return (
            <Fragment key={key}>
              <TableRow {...groupRowProps(display, "")}>
                <GroupNameCell
                  name={group.name}
                  detail={detail}
                  display={display}
                />
                <TableCell className="text-right tabular-nums">
                  <Money value={group.value} currency={CURRENCY} />
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  <Percent ratio={share(group.value, total)} signed={false} />
                </TableCell>
                {insured ? (
                  <>
                    <TableCell className="text-right tabular-nums">
                      <Money value={group.covered} currency={CURRENCY} />
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      {Number(group.above) > 0 ? (
                        <Money value={group.above} currency={CURRENCY} />
                      ) : (
                        <>
                          <span aria-hidden="true">—</span>
                          <span className="sr-only">Dentro do limite</span>
                        </>
                      )}
                    </TableCell>
                  </>
                ) : null}
              </TableRow>
              {open
                ? group.titles.map((title) => (
                    <TableRow key={title.instrument_id}>
                      <PositionNameCell
                        href={investmentPath(title, chosen)}
                        label={title.name}
                        memberLabel={title.name}
                        display={{ kind: "member" }}
                      />
                      <TableCell className="text-right tabular-nums">
                        <Money value={title.value} currency={CURRENCY} />
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        <Percent
                          ratio={share(title.value, total)}
                          signed={false}
                        />
                      </TableCell>
                      {insured ? (
                        <>
                          {/* The limit is the conglomerate's, not the title's. */}
                          <TableCell colSpan={2}>
                            <span className="sr-only">
                              Calculado por conglomerado
                            </span>
                          </TableCell>
                        </>
                      ) : null}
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
            <Money value={value} currency={CURRENCY} />
          </TableCell>
          <TableCell className="text-right tabular-nums">
            <Percent ratio={share(value, total)} signed={false} />
          </TableCell>
          {insured ? (
            <>
              {/* Over the ceiling, the totals are the bar's: what the FGC
                  pays, and the rest with what is over the limit. */}
              <TableCell className="text-right tabular-nums">
                <Money
                  value={String(Number(covered) - overCeiling)}
                  currency={CURRENCY}
                />
                {overCeiling > 0 ? (
                  <span className="block text-sm font-normal text-muted-foreground">
                    <Money value={covered} currency={CURRENCY} /> até o limite
                    de cada um
                  </span>
                ) : null}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                <Money
                  value={String(Number(above) + overCeiling)}
                  currency={CURRENCY}
                />
                {overCeiling > 0 ? (
                  <span className="block text-sm font-normal text-muted-foreground">
                    inclui{" "}
                    <Money value={String(overCeiling)} currency={CURRENCY} />{" "}
                    acima do teto
                  </span>
                ) : null}
              </TableCell>
            </>
          ) : null}
        </TableRow>
      </TableFooter>
    </Table>
  )
  return insured ? table : <div className="min-w-0 lg:w-[70%]">{table}</div>
}

function Method() {
  return (
    <details className="text-sm">
      <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
        Sobre o cálculo
      </summary>
      <ul className="mt-3 grid list-disc gap-2 pl-5 text-muted-foreground">
        <li>
          Cada portfólio é um CPF. O FGC garante até R$ 250 mil por CPF em cada
          conglomerado financeiro, somando principal e juros até a data da
          liquidação, em todas as plataformas. Cobre CDB, RDB, LC, LCI, LCA e
          LCD.
        </li>
        <li>
          O conglomerado é o do último cadastro do Banco Central. Um emissor em
          liquidação fica no conglomerado que tinha antes do decreto, que é o
          que o FGC considera.
        </li>
        <li>
          Cooperativas de crédito têm o FGCoop: até R$ 250 mil por CPF em cada
          cooperativa, sem o teto de R$ 1 milhão.
        </li>
        <li>
          O FGC paga no máximo R$ 1 milhão ao mesmo CPF a cada 4 anos, contados
          da primeira liquidação em que pagou a ele. Garantias já recebidas
          nesse período reduzem o que resta; o aplicativo do FGC mostra o saldo
          do CPF.
        </li>
        <li>
          Em conta conjunta, o limite é da conta, dividido em partes iguais
          entre os titulares. O cálculo considera cada título de um titular só.
        </li>
        <li>
          Os valores são brutos, na curva, antes do IR. Debêntures, CRI e CRA
          não têm garantia e ficam agrupados pelo CNPJ do emissor; no CRI e no
          CRA, o emissor é a securitizadora, não a empresa que deve.
        </li>
      </ul>
    </details>
  )
}

export function GuaranteesView({
  data,
  portfolios,
}: {
  data: Guarantees
  portfolios: PortfolioItem[]
}) {
  usePortfolioSwitcher(data.portfolio_id, portfolios)
  const total = sumDecimals([
    ...data.insured.map((group) => group.value),
    ...data.unsecured_groups.map((group) => group.value),
  ])
  const empty = data.insured.length === 0 && data.unsecured_groups.length === 0
  return (
    <div className="grid min-w-0 gap-8">
      <PageHeader
        title="Quanto do dinheiro está garantido"
        description={
          empty ? (
            "Quanto da renda fixa privada o FGC cobre, por conglomerado."
          ) : (
            <Conclusion data={data} />
          )
        }
      />
      {empty ? (
        <Empty className="min-h-64 border px-6 py-12">
          <EmptyHeader>
            <EmptyTitle role="heading" aria-level={2} className="text-lg">
              Nenhum título de renda fixa privada em carteira
            </EmptyTitle>
            <EmptyDescription>
              CDB, LCI, LCA, debêntures, CRI e CRA em carteira aparecem aqui,
              com o que o FGC cobre de cada conglomerado.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <>
          <GuaranteeBar data={data} total={total} />
          {data.insured.length > 0 ? (
            <section
              aria-labelledby="insured-title"
              className="grid min-w-0 gap-4"
            >
              <h2 id="insured-title" className="text-lg font-medium">
                Por conglomerado
              </h2>
              <GroupTable
                caption="Renda fixa bancária por conglomerado, com o que a garantia cobre"
                nameLabel="Conglomerado"
                groups={data.insured}
                total={total}
                insured
                overCeiling={overCeilingOf(data)}
              />
            </section>
          ) : null}
          {data.unsecured_groups.length > 0 ? (
            <section
              aria-labelledby="unsecured-title"
              className="grid min-w-0 gap-4"
            >
              <h2 id="unsecured-title" className="text-lg font-medium">
                Sem garantia
              </h2>
              <GroupTable
                caption="Debêntures, CRI e CRA por emissor"
                nameLabel="Emissor"
                groups={data.unsecured_groups}
                total={total}
                insured={false}
              />
            </section>
          ) : null}
          <Method />
        </>
      )}
    </div>
  )
}
