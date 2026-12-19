"use client"

import { Fragment, useEffect, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { api } from "@/lib/client"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { ChevronDown, Pencil } from "lucide-react"
import { Money, Percent } from "@/components/shared/figure"
import { useInvestmentNavigation } from "@/components/shell/investment-navigation"
import { PageHeader } from "@/components/shared/page-header"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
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
  Allocation,
  AllocationClass,
  AllocationGroup,
  AllocationItem,
  PortfolioItem,
} from "@/lib/api"
import { investmentPath } from "@/lib/asset-routes"
import { useChosenPortfolio } from "@/hooks/use-chosen-portfolio"
import { investmentPercent } from "@/lib/investments/format"
import { allocationBar } from "@/lib/reports/allocation-bar"
import { cn } from "@/lib/utils"

const CURRENCY = "BRL"

const GROUPS: Record<
  AllocationGroup,
  { label: string; phrase: string; of: string }
> = {
  equity: {
    label: "Renda variável",
    phrase: "em renda variável",
    of: "da renda variável",
  },
  fixed_income: {
    label: "Renda fixa",
    phrase: "em renda fixa",
    of: "da renda fixa",
  },
  alternative: {
    label: "Alternativos",
    phrase: "em alternativos",
    of: "dos alternativos",
  },
}

const CLASSES: Record<AllocationClass, string> = {
  stocks: "Ações",
  fii: "FII",
  etf: "ETF",
  bdr: "BDR",
  equity_funds: "Fundos de ações",
  other_listed: "Outros na bolsa",
  post: "Pós-fixado",
  pre: "Prefixado",
  inflation: "Inflação",
  multimarket: "Multimercados",
  currency: "Cambial",
}

/** Allocation is not per CPF: "Todos" sums every portfolio, as in the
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
          value === "all" ? "/allocation" : `/allocation?portfolio_id=${value}`
        ),
    })
    return () => setWallet(null)
  }, [portfolioId, portfolios, router, setWallet])
}

function share(value: string | number, total: string | number) {
  return Number(total) > 0 ? Number(value) / Number(total) : 0
}

/** A row that opens the rows under it: a group into its classes, a class
 *  into its investments. The row toggles too, as in Investimentos. */
function ToggleName({
  label,
  count,
  noun,
  expanded,
  onToggle,
  indent,
}: {
  label: string
  count: number
  noun: string
  expanded: boolean
  onToggle: () => void
  indent: boolean
}) {
  return (
    <TableHead
      scope="row"
      className="h-auto py-2 align-middle whitespace-normal"
    >
      <button
        type="button"
        aria-expanded={expanded}
        onClick={(event) => {
          // The row toggles too: once is enough.
          event.stopPropagation()
          onToggle()
        }}
        className={cn(
          "rounded-sm text-left outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring",
          indent ? "ml-4 font-normal" : "font-medium"
        )}
      >
        {label}
        <span className="sr-only">
          , {count} {noun}
        </span>
        <ChevronDown
          aria-hidden
          className={cn(
            "ml-1 inline size-4 align-[-0.2em] text-muted-foreground transition-transform motion-reduce:transition-none",
            expanded && "rotate-180"
          )}
        />
      </button>
    </TableHead>
  )
}

// Color tells the group apart, never the class: the label says the class.
const GROUP_COLORS: Record<AllocationGroup, string> = {
  equity: "bg-chart-3",
  fixed_income: "bg-chart-4",
  alternative: "bg-chart-2",
}

/** The portfolio as one bar: a block per group, split into its classes.
 *  Parts under 5% have no label; the hint and the table have them. */
function AllocationBar({ data }: { data: Allocation }) {
  const groups = allocationBar(data.groups, data.total)
  const percent = (ratio: number) => investmentPercent(ratio, 1, false)
  const description = groups
    .map(
      (group) =>
        `${GROUPS[group.key].label} ${percent(group.share)}: ${group.classes
          .map((entry) => `${CLASSES[entry.key]} ${percent(entry.share)}`)
          .join(", ")}`
    )
    .join("; ")
  return (
    <figure className="mb-4 grid min-w-0 gap-2">
      <div aria-hidden className="flex gap-1 text-sm">
        {groups.map((group) => (
          <div
            key={group.key}
            style={{ width: `${group.share * 100}%` }}
            className="min-w-0 pr-2 font-medium"
          >
            {group.labeled ? (
              <>
                {GROUPS[group.key].label}
                <span className="block font-normal text-muted-foreground tabular-nums">
                  <Percent ratio={group.share} signed={false} />
                  {/* The value, as the strip above the page had it; on a
                      phone the table has it. */}
                  <span className="hidden sm:inline">
                    {" · "}
                    <Money
                      value={
                        data.groups.find((entry) => entry.key === group.key)
                          ?.value ?? 0
                      }
                      currency={CURRENCY}
                    />
                  </span>
                </span>
              </>
            ) : null}
          </div>
        ))}
      </div>
      <div
        role="img"
        aria-label={description}
        className="flex h-7 gap-1 overflow-hidden rounded-sm"
      >
        {groups.map((group) => (
          <div
            key={group.key}
            style={{ width: `${group.share * 100}%` }}
            className="flex min-w-0 gap-0.5"
          >
            {group.classes.map((entry) => (
              <Tooltip key={entry.key}>
                <TooltipTrigger
                  render={
                    <div
                      style={{ width: `${entry.ofGroup * 100}%` }}
                      className={cn("h-full", GROUP_COLORS[group.key])}
                    />
                  }
                />
                <TooltipContent>
                  {CLASSES[entry.key]} ·{" "}
                  <Percent ratio={entry.share} signed={false} /> da carteira
                </TooltipContent>
              </Tooltip>
            ))}
          </div>
        ))}
      </div>
      <div aria-hidden className="flex gap-1 text-sm">
        {groups.map((group) => (
          <div
            key={group.key}
            style={{ width: `${group.share * 100}%` }}
            className="flex min-w-0 gap-0.5"
          >
            {group.classes.map((entry) => (
              <div
                key={entry.key}
                style={{ width: `${entry.ofGroup * 100}%` }}
                className="min-w-0 pr-1.5"
              >
                {entry.labeled ? (
                  <>
                    {CLASSES[entry.key]}
                    <span className="block text-muted-foreground tabular-nums">
                      <Percent ratio={entry.share} signed={false} />
                    </span>
                  </>
                ) : null}
              </div>
            ))}
          </div>
        ))}
      </div>
    </figure>
  )
}

/** "Fundo · Renda Fixa · indexador presumido": what the investment is. */
function ClassEditor({
  item,
  groups,
  onSaved,
}: {
  item: AllocationItem
  groups: Allocation["groups"]
  onSaved: (group: AllocationGroup, key: AllocationClass) => void
}) {
  const router = useRouter()
  const initial = item.manual ? item.allocation_class : "auto"
  const [open, setOpen] = useState(false)
  const [choice, setChoice] = useState<AllocationClass | "auto">(initial)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const id = `allocation-${item.instrument_id}`
  const automatic = item.mixed_automatic_classes
    ? "Automática por título"
    : `Automática (${CLASSES[item.automatic_class]})`

  async function save() {
    const key = choice === "auto" ? item.automatic_class : choice
    const target = groups.find((group) =>
      group.classes.some((entry) => entry.key === key)
    )
    if (!target || saving) return
    setSaving(true)
    setError("")
    try {
      await api(`/api/allocation/${item.instrument_id}`, {
        method: "PUT",
        body: {
          allocation_class: choice === "auto" ? null : choice,
          version: item.version,
          additional_versions: item.additional_versions,
        },
        fallback: "Não foi possível salvar a classe.",
      })
      setOpen(false)
      onSaved(target.key, key)
      router.refresh()
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Não foi possível salvar a classe."
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (saving) return
        if (next) {
          setChoice(initial)
          setError("")
        }
        setOpen(next)
      }}
    >
      <DialogTrigger
        render={
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="ml-1 align-middle text-muted-foreground"
            aria-label={`Alterar classe de ${item.name}`}
            title="Alterar classe"
          />
        }
      >
        <Pencil />
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Alterar classe de {item.name}</DialogTitle>
          <DialogDescription>
            {item.additional_versions &&
              "A mudança inclui todos os CDBs desta linha. "}
            A escolha vale apenas para a alocação, em todos os seus portfólios.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-2">
          <Label htmlFor={id}>Classe de alocação</Label>
          <Select
            value={choice}
            disabled={saving}
            onValueChange={(value) => {
              if (value) setChoice(value)
            }}
          >
            <SelectTrigger id={id} className="w-full">
              <SelectValue>
                {choice === "auto" ? automatic : CLASSES[choice]}
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="auto">{automatic}</SelectItem>
              {groups.map((group) => (
                <SelectGroup key={group.key}>
                  <SelectLabel>{GROUPS[group.key].label}</SelectLabel>
                  {group.classes.map((entry) => (
                    <SelectItem key={entry.key} value={entry.key}>
                      {CLASSES[entry.key]}
                    </SelectItem>
                  ))}
                </SelectGroup>
              ))}
            </SelectContent>
          </Select>
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button
            variant="outline"
            disabled={saving}
            onClick={() => setOpen(false)}
          >
            Cancelar
          </Button>
          <Button disabled={saving || choice === initial} onClick={save}>
            {saving ? "Salvando…" : "Salvar"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function itemDetail(item: AllocationItem) {
  if (item.manual) return `${item.detail} · classe manual`
  return item.presumed ? `${item.detail} · indexador presumido` : item.detail
}

/** The groups, open by default into their classes; each class opens into
 *  its investments, the largest first. */
function AllocationTable({ data }: { data: Allocation }) {
  const chosen = useChosenPortfolio()
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set())
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set())
  const flip =
    (setter: typeof setClosed) =>
    (key: string): void =>
      setter((current) => {
        const next = new Set(current)
        if (!next.delete(key)) next.add(key)
        return next
      })
  const toggleGroup = flip(setClosed)
  const toggleClass = flip(setOpened)
  const groups = data.groups.filter((group) => Number(group.value) > 0)
  return (
    <Table className="min-w-2xl table-fixed [&_td]:px-3 [&_th]:px-3">
      <TableCaption className="sr-only">
        Valor bruto em renda variável, renda fixa e alternativos, cada um aberto
        nas suas classes e nos investimentos de cada classe
      </TableCaption>
      <colgroup>
        <col style={{ width: "60%" }} />
        <col style={{ width: "20%" }} />
        <col style={{ width: "20%" }} />
      </colgroup>
      <TableHeader>
        <TableRow>
          <TableHead scope="col">Classe</TableHead>
          <TableHead scope="col" className="text-right">
            Valor bruto
          </TableHead>
          <TableHead scope="col" className="text-right">
            Parte do total
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {groups.map((group) => {
          const groupOpen = !closed.has(group.key)
          const classes = group.classes.filter(
            (entry) => Number(entry.value) > 0
          )
          return (
            <Fragment key={group.key}>
              <TableRow
                className="cursor-pointer"
                onClick={() => toggleGroup(group.key)}
              >
                <ToggleName
                  label={GROUPS[group.key].label}
                  count={classes.length}
                  noun={classes.length === 1 ? "classe" : "classes"}
                  expanded={groupOpen}
                  onToggle={() => toggleGroup(group.key)}
                  indent={false}
                />
                <TableCell className="text-right font-medium tabular-nums">
                  <Money value={group.value} currency={CURRENCY} />
                </TableCell>
                <TableCell className="text-right font-medium tabular-nums">
                  <Percent
                    ratio={share(group.value, data.total)}
                    signed={false}
                  />
                </TableCell>
              </TableRow>
              {groupOpen
                ? classes.map((entry) => {
                    const members = data.items.filter(
                      (item) => item.allocation_class === entry.key
                    )
                    const classOpen = opened.has(entry.key)
                    return (
                      <Fragment key={entry.key}>
                        <TableRow
                          className="cursor-pointer"
                          onClick={() => toggleClass(entry.key)}
                        >
                          <ToggleName
                            label={CLASSES[entry.key]}
                            count={members.length}
                            noun={
                              members.length === 1
                                ? "investimento"
                                : "investimentos"
                            }
                            expanded={classOpen}
                            onToggle={() => toggleClass(entry.key)}
                            indent
                          />
                          <TableCell className="text-right tabular-nums">
                            <Money value={entry.value} currency={CURRENCY} />
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            <Percent
                              ratio={share(entry.value, data.total)}
                              signed={false}
                            />
                            {/* The class inside its group. */}
                            <span className="block text-sm text-muted-foreground">
                              <Percent
                                ratio={share(entry.value, group.value)}
                                signed={false}
                              />{" "}
                              {GROUPS[group.key].of}
                            </span>
                          </TableCell>
                        </TableRow>
                        {classOpen
                          ? members.map((item) => (
                              <TableRow key={item.instrument_id}>
                                <TableHead
                                  scope="row"
                                  className="h-auto py-2 align-middle font-normal whitespace-normal"
                                >
                                  <span className="ml-8 inline-block">
                                    {item.additional_versions ? (
                                      item.name
                                    ) : (
                                      <Link
                                        href={investmentPath(item, chosen)}
                                        aria-label={`Ver detalhes de ${item.name}`}
                                        className="rounded-sm outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                                      >
                                        {item.name}
                                      </Link>
                                    )}
                                    <ClassEditor
                                      item={item}
                                      groups={data.groups}
                                      onSaved={(group, key) => {
                                        setClosed((current) => {
                                          const next = new Set(current)
                                          next.delete(group)
                                          return next
                                        })
                                        setOpened((current) =>
                                          new Set(current).add(key)
                                        )
                                      }}
                                    />
                                    <span className="block text-sm text-muted-foreground">
                                      {itemDetail(item)}
                                    </span>
                                  </span>
                                </TableHead>
                                <TableCell className="text-right tabular-nums">
                                  <Money
                                    value={item.value}
                                    currency={CURRENCY}
                                  />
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
                  })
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
          Uma classe escolhida manualmente tem prioridade sobre as regras
          automáticas abaixo.
        </li>
        <li>
          Renda variável: ações, FII, ETF e BDR pelo tipo do ativo na B3
          (Fiagro, FI-Infra e FIP-IE em “Outros na bolsa”) e os fundos de ações.
        </li>
        <li>
          Renda fixa pelo indexador: Selic e CDI são pós-fixados, IPCA e IGP-M
          são inflação. O Tesouro vai pelo título; CDB, LCI, LCA e afins, pelo
          cadastro; debêntures, CRI e CRA, pela taxa da emissão.
        </li>
        <li>
          Fundos e previdência vão pela classe da CVM ou da ANBIMA: ações em
          renda variável, multimercados (e balanceados) e cambiais em
          alternativos. Um fundo de renda fixa vai pelo índice ou título que o
          nome cita: IMA-B, IPCA, IGP-M, NTN-B, IDkA ou “juro real” em inflação;
          IRF-M, pré, NTN-F ou LTN em prefixado; Selic, DI, CDI ou IMA-S em
          pós-fixado. Sem nenhum deles, o indexador é presumido: inflação nos
          “Indexados” da ANBIMA, pós-fixado nos demais.
        </li>
        <li>
          Os valores são brutos, como em Investimentos: o IR retido no resgate
          ou pago por DARF não sai deles. Vendas a descoberto não entram.
        </li>
      </ul>
    </details>
  )
}

export function AllocationView({
  data,
  portfolios,
}: {
  data: Allocation
  portfolios: PortfolioItem[]
}) {
  usePortfolioSwitcher(data.portfolio_id ?? null, portfolios)
  const empty = data.items.length === 0
  const largest = [...data.groups].sort(
    (a, b) => Number(b.value) - Number(a.value)
  )[0]
  return (
    <div className="grid min-w-0 gap-8">
      <PageHeader
        title="Onde o dinheiro está"
        description={
          empty || !largest ? (
            "A carteira em renda variável, renda fixa e alternativos."
          ) : (
            <>
              <Percent
                ratio={share(largest.value, data.total)}
                signed={false}
              />{" "}
              da carteira está {GROUPS[largest.key].phrase}.
            </>
          )
        }
      />
      {empty ? (
        <Empty className="min-h-64 border px-6 py-12">
          <EmptyHeader>
            <EmptyTitle role="heading" aria-level={2} className="text-lg">
              Nenhum investimento em carteira
            </EmptyTitle>
            <EmptyDescription>
              Os investimentos em carteira aparecem aqui, divididos em renda
              variável, renda fixa e alternativos.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <>
          <section
            aria-labelledby="classes-title"
            className="grid min-w-0 gap-4"
          >
            <h2 id="classes-title" className="text-lg font-medium">
              Por classe
            </h2>
            <AllocationBar data={data} />
            <AllocationTable data={data} />
          </section>

          <Method />
        </>
      )}
    </div>
  )
}
