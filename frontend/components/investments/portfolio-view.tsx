"use client"

import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react"
import Link from "next/link"
import { CircleCheck, Plus, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Alert, AlertAction, AlertDescription } from "@/components/ui/alert"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty"
import { TableCell, TableHead, TableRow } from "@/components/ui/table"
import type {
  ClosedPosition,
  CorporateKind,
  FundProduct,
  MarketDataActivity,
  PortfolioOverview,
  Position,
} from "@/lib/api"
import {
  PortfolioActivityLine,
  useQuoteRefresh,
} from "@/components/investments/portfolio-activity"
import { FundMovementForm, focusFund } from "@/components/funds/movement-form"
import {
  BondMovementForm,
  focusBond,
} from "@/components/government-bonds/movement-form"
import {
  BankMovementForm,
  focusBank,
} from "@/components/bank-securities/movement-form"
import {
  CorporateMovementForm,
  focusCorporate,
} from "@/components/corporate-debt/movement-form"
import { investmentPath } from "@/lib/asset-routes"
import { PositionsDataTable } from "@/components/investments/positions-data-table"
import { focusTicker, InvestmentForm } from "@/components/listed/movement-form"
import { Dialog, DialogContent } from "@/components/ui/dialog"
import { PageHeader } from "@/components/shared/page-header"
import { useInvestmentNavigation } from "@/components/shell/investment-navigation"
import {
  groupReturnsPath,
  sortPositions,
  mergeOpen,
  summarizePositionResults,
  summarizePositions,
  type GroupReturns,
  type PositionSort,
} from "@/lib/investments/position-summary"
import {
  closedPositionsHref,
  portfolioTrail,
  walletQuery,
} from "@/lib/investments/context"
import { Money, Percent, ResultChange } from "@/components/shared/figure"
import { apiResult } from "@/lib/client"
import {
  PositionRow,
  PositionSummary,
  openColumns,
} from "@/components/investments/position-row"
import { RegisterMenu } from "@/components/investments/register-menu"
import { linkPlace, type RegisterLink } from "@/lib/investments/register-link"

function updateLocation(value: string, nextSort: PositionSort) {
  window.history.replaceState(
    null,
    "",
    `/investments?${walletQuery(value === "all" ? undefined : Number(value), nextSort)}`
  )
}

const portfolioList = new Intl.ListFormat("pt-BR", {
  style: "long",
  type: "conjunction",
})

export function PortfolioView({
  portfolio,
  initialPositions,
  initialClosed = [],
  initialClosedNotice = 0,
  initialPortfolioId,
  initialSort = { field: "market_value", direction: "descending" },
  initialReturn = null,
  initialActivity = null,
  registerLink = null,
}: {
  portfolio: PortfolioOverview
  initialPositions: Position[]
  initialClosed?: ClosedPosition[]
  /** Time-weighted, before IR, of the positions together. */
  initialReturn?: string | null
  /** Positions closed by the action that led here (e.g. a note import). */
  initialClosedNotice?: number
  initialPortfolioId?: number
  initialSort?: PositionSort
  /** The update queue as the page came: the status line's first state. */
  initialActivity?: MarketDataActivity | null
  /** `?register=...`: the movement form the address asks for, filled. */
  registerLink?: RegisterLink | null
}) {
  const [selected, setSelected] = useState(
    initialPortfolioId ? String(initialPortfolioId) : "all"
  )
  const [positions, setPositions] = useState(initialPositions)
  // Whose positions are on screen: another portfolio's while the one just
  // chosen loads, or if it failed to.
  const [loaded, setLoaded] = useState(selected)
  const [switched, setSwitched] = useState(false)
  const [switchFailed, setSwitchFailed] = useState(false)
  const [groupReturn, setGroupReturn] = useState(initialReturn)
  const [closed, setClosed] = useState(initialClosed)
  const [closedNotice, setClosedNotice] = useState(initialClosedNotice)
  const linked = registerLink?.segment
  const [investmentOpen, setInvestmentOpen] = useState(linked === "listed")
  const [fundOpen, setFundOpen] = useState<FundProduct | null>(
    linked === "funds" ? registerLink!.product : null
  )
  // The product stays while the dialog plays its closing animation.
  const [fundShown, setFundShown] = useState<FundProduct>(
    registerLink?.product ?? "fund"
  )
  if (fundOpen && fundOpen !== fundShown) setFundShown(fundOpen)
  const [bondOpen, setBondOpen] = useState(linked === "government-bonds")
  const [bankOpen, setBankOpen] = useState(linked === "bank-securities")
  const [corporateOpen, setCorporateOpen] = useState<CorporateKind | null>(
    linked === "corporate-debt" ? registerLink!.kind : null
  )
  // The kind stays while the dialog plays its closing animation.
  const [corporateShown, setCorporateShown] = useState<CorporateKind>(
    registerLink?.kind ?? "debenture"
  )
  // The address's form is filled once; opened again from the menu, it
  // starts empty, and the address no longer asks for it.
  const [prefill, setPrefill] = useState(registerLink)
  const linkPlaceIds = registerLink
    ? linkPlace(registerLink, portfolio.portfolios, portfolio.accounts)
    : {}
  const formPortfolioId =
    (prefill ? linkPlaceIds.portfolioId : undefined) ??
    (selected === "all" ? undefined : Number(selected))
  const formAccountId = prefill ? linkPlaceIds.accountId : undefined
  const anyFormOpen =
    investmentOpen ||
    fundOpen !== null ||
    bondOpen ||
    bankOpen ||
    corporateOpen !== null
  if (prefill && !anyFormOpen) setPrefill(null)
  const linkForgotten = !!registerLink && !prefill
  if (corporateOpen && corporateOpen !== corporateShown)
    setCorporateShown(corporateOpen)
  const [formPending, setFormPending] = useState(false)
  // Operations saved on this visit: announced to screen readers and agents,
  // since the dialog closes without a word.
  const [saved, setSaved] = useState(0)
  const [sort, setSort] = useState<PositionSort>(initialSort)
  const portfolioSummary = summarizePositions(positions)
  const latestChangeDate = positions.reduce<string | null>(
    (latest, item) =>
      item.daily_change_date &&
      (latest == null || item.daily_change_date > latest)
        ? item.daily_change_date
        : latest,
    null
  )
  const portfolioValue =
    portfolioSummary.excluded === 0 ? portfolioSummary.marketValue : null
  // Only the latest load may write: a poll of the portfolio left behind
  // must not overwrite the one just chosen.
  const loadRequest = useRef(0)
  const loadPositions = useCallback(
    async (value = selected, { poll = false } = {}) => {
      const request = ++loadRequest.current
      const current = () => request === loadRequest.current
      const query = value === "all" ? "" : `?portfolio_id=${value}`
      // A failed request (e.g. the API restarting) keeps the current data; the
      // next poll or refresh tries again.
      const read = async <T,>(path: string) => {
        try {
          const response = await apiResult<T>(path)
          return response.ok ? response.body : null
        } catch {
          return null
        }
      }
      // A poll while quotes arrive asks for the positions only: the closed
      // ones do not change with quotes, and the portfolio's return (its
      // whole evolution, on the server) waits for the last sync to end.
      // The closed ones take longer (each one's return is worked out on the
      // server): the open positions are shown as soon as they arrive.
      const closedRequest = poll
        ? Promise.resolve(null)
        : read<ClosedPosition[]>(`/api/positions/closed${query}`).then(
            (list) => {
              if (list && current()) setClosed(list)
              return list
            }
          )
      const next = await read<Position[]>(`/api/positions${query}`)
      if (!current()) return { closed: null, failed: false }
      if (next) {
        setPositions(next)
        setLoaded(value)
        const stillSyncing = next.some((item) =>
          ["pending", "syncing"].includes(item.sync.status)
        )
        if (!next.length) setGroupReturn(null)
        else if (!(poll && stillSyncing)) {
          const returns = await read<GroupReturns>(
            groupReturnsPath(
              next.map((item) => item.instrument_id),
              value === "all" ? undefined : Number(value)
            )
          )
          // A failed request keeps the percentage on screen.
          if (returns && current()) setGroupReturn(returns.result_percentage)
        }
      }
      const nextClosed = await closedRequest
      return { closed: current() ? nextClosed : null, failed: next == null }
    },
    [selected]
  )
  /** Reload after an operation and tell the investor about positions it closed. */
  async function reloadAfterOperation() {
    const before = new Set(positions.map((item) => item.instrument_id))
    const { closed: nextClosed } = await loadPositions()
    const ended =
      nextClosed?.filter((item) => before.has(item.instrument_id)).length ?? 0
    if (ended) setClosedNotice(ended)
  }
  const multiplePortfolios = portfolio.portfolios.length >= 2
  const closedHref = closedPositionsHref(
    selected === "all" ? undefined : Number(selected)
  )
  const importHref = `/investments/import${selected === "all" ? "" : `?portfolio=${selected}`}`
  const selectPortfolio = useCallback(
    (value: string) => {
      setSelected(value)
      setClosedNotice(0)
      setSwitched(true)
      setSwitchFailed(false)
      updateLocation(value, sort)
      void loadPositions(value).then(({ failed }) => {
        if (failed) setSwitchFailed(true)
      })
    },
    [sort, loadPositions]
  )
  const portfolioName = (value: string) =>
    portfolio.portfolios.find((item) => String(item.id) === value)?.name ??
    "Todos"
  const switching = loaded !== selected
  const { setWallet, setParent, setScope } = useInvestmentNavigation()
  const portfolios = portfolio.portfolios
  useEffect(() => {
    // An investment opened from here starts as "Posições > <portfólio>".
    const id = selected === "all" ? undefined : Number(selected)
    setParent(
      portfolioTrail(portfolios, id, `/investments?${walletQuery(id, sort)}`)
    )
    setScope({ portfolioId: id, section: "open" })
  }, [portfolios, selected, sort, setParent, setScope])
  useEffect(() => {
    if (!multiplePortfolios) return
    setWallet({
      options: [
        { value: "all", label: "Todos" },
        ...portfolio.portfolios.map((item) => ({
          value: String(item.id),
          label: item.name,
        })),
      ],
      selected,
      onSelect: selectPortfolio,
    })
    return () => setWallet(null)
  }, [
    multiplePortfolios,
    portfolio.portfolios,
    selected,
    selectPortfolio,
    setWallet,
  ])
  const title = "Investimentos"
  const count = `${positions.length} ${positions.length === 1 ? "investimento" : "investimentos"}`
  const description = !multiplePortfolios
    ? count
    : selected === "all"
      ? `${count} · ${portfolio.portfolios.length} portfólios · ${portfolioList.format(portfolio.portfolios.map((item) => item.name))}`
      : `Portfólio · ${count}`
  // The quotes of the listed investments, on opening and every minute
  // after, through the update queue (what is held first). Fund quotas,
  // Tesouro Direto and the curves change once a day, in the daily round,
  // which goes through the same queue and the same line.
  const isListed = (item: Position) =>
    (item.asset_class ?? "equity") === "equity"
  const listedIds = positions.filter(isListed).map((item) => item.instrument_id)
  const reloadWhileUpdating = useCallback(
    () => loadPositions(selected, { poll: true }),
    [loadPositions, selected]
  )
  const heldIds = positions.map((item) => item.instrument_id)
  useQuoteRefresh({
    instrumentIds: listedIds,
    heldIds,
    syncingIds: positions
      .filter((item) => ["pending", "syncing"].includes(item.sync.status))
      .map((item) => item.instrument_id),
    onProgress: reloadWhileUpdating,
    onSettled: reloadWhileUpdating,
  })
  // When a quote on the screen was last asked for: the line's idle text
  // before any round ends in this session.
  const quotesUpdatedAt = positions.reduce<string | null>(
    (latest, item) =>
      item.current_price_updated_at &&
      (latest == null || item.current_price_updated_at > latest)
        ? item.current_price_updated_at
        : latest,
    null
  )
  // The address's form, once closed, leaves the address too: a reload
  // must not open it again.
  const forgetLink = useEffectEvent(() => updateLocation(selected, sort))
  useEffect(() => {
    if (linkForgotten) forgetLink()
  }, [linkForgotten])
  const forgetClosedNotice = useEffectEvent(() => {
    // The import's "closed" notice is shown once; a reload must not repeat it.
    if (initialClosedNotice) updateLocation(selected, sort)
  })
  useEffect(() => {
    const timer = window.setTimeout(forgetClosedNotice, 0)
    return () => window.clearTimeout(timer)
  }, [])
  return (
    <div
      className="grid min-w-0 gap-8"
      aria-busy={switching && !switchFailed ? true : undefined}
    >
      <PageHeader
        title={title}
        description={description}
        actions={
          // An empty portfolio's only action lives in the empty state below.
          positions.length > 0 || closed.length > 0 ? (
            <>
              {/* Where the refresh button was: the title keeps its two lines. */}
              {positions.length > 0 ? (
                <div className="mr-2">
                  <PortfolioActivityLine
                    initial={initialActivity}
                    heldIds={heldIds}
                    fallbackUpdatedAt={quotesUpdatedAt}
                  />
                </div>
              ) : null}
              <RegisterMenu
                importHref={importHref}
                onManual={() => setInvestmentOpen(true)}
                onFund={setFundOpen}
                onBond={() => setBondOpen(true)}
                onBank={() => setBankOpen(true)}
                onCorporate={setCorporateOpen}
              >
                <Plus /> Registrar operação
              </RegisterMenu>
            </>
          ) : null
        }
      />
      <p role="status" className="sr-only">
        {saved === 0
          ? ""
          : saved === 1
            ? "Operação registrada."
            : `Operação registrada. ${saved} registradas nesta visita.`}
      </p>
      <p role="status" className="sr-only">
        {!switched || switchFailed
          ? ""
          : switching
            ? "Carregando o portfólio."
            : `${portfolioName(loaded)}: ${count}.`}
      </p>
      {switching && switchFailed ? (
        <p role="alert" className="text-sm text-destructive">
          Não foi possível carregar {portfolioName(selected)}. Os números abaixo
          são de {portfolioName(loaded)}.{" "}
          <Button
            variant="link"
            className="h-auto p-0 align-baseline"
            onClick={() => selectPortfolio(selected)}
          >
            Tentar novamente
          </Button>
        </p>
      ) : null}
      {positions.length > 0 ? (
        <PositionSummary positions={positions} percentage={groupReturn} />
      ) : null}
      {closedNotice > 0 ? (
        <Alert role="status">
          <CircleCheck aria-hidden="true" />
          <AlertDescription>
            <p>
              {closedNotice === 1
                ? "A importação zerou 1 investimento."
                : `A importação zerou ${closedNotice} investimentos.`}{" "}
              <Link
                href={closedHref}
                className="rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                Ver encerrados
              </Link>
            </p>
          </AlertDescription>
          <AlertAction className="top-1/2 -translate-y-1/2">
            <Button
              size="icon-sm"
              variant="ghost"
              aria-label="Fechar aviso"
              onClick={() => setClosedNotice(0)}
            >
              <X />
            </Button>
          </AlertAction>
        </Alert>
      ) : null}
      {positions.length === 0 && closed.length > 0 ? (
        <Empty className="min-h-64 border px-6 py-12">
          <EmptyHeader>
            <EmptyTitle role="heading" aria-level={2} className="text-lg">
              Nenhum investimento em carteira
            </EmptyTitle>
            <EmptyDescription>
              Você vendeu tudo o que tinha. O resultado dos investimentos
              encerrados continua disponível.
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <Button
              variant="outline"
              nativeButton={false}
              render={<Link href={closedHref} />}
            >
              Ver encerrados
            </Button>
          </EmptyContent>
        </Empty>
      ) : positions.length === 0 ? (
        <section aria-labelledby="investments-title">
          <Empty className="min-h-96 border px-6 py-12">
            <EmptyHeader>
              <EmptyTitle
                id="investments-title"
                role="heading"
                aria-level={2}
                className="text-lg"
              >
                Sua carteira ainda está vazia
              </EmptyTitle>
              <EmptyDescription>
                <span className="block">
                  Você ainda não tem investimentos cadastrados.
                </span>
                <span className="block">
                  Comece adicionando o primeiro investimento à sua carteira.
                </span>
              </EmptyDescription>
            </EmptyHeader>
            <EmptyContent>
              <RegisterMenu
                importHref={importHref}
                onManual={() => setInvestmentOpen(true)}
                onFund={setFundOpen}
                onBond={() => setBondOpen(true)}
                onBank={() => setBankOpen(true)}
                onCorporate={setCorporateOpen}
              >
                Registrar operação
              </RegisterMenu>
            </EmptyContent>
          </Empty>
        </section>
      ) : (
        <PositionsDataTable
          positions={positions}
          columns={openColumns}
          caption="Investimentos"
          sort={sort}
          onSort={(next) => {
            setSort(next)
            updateLocation(selected, next)
          }}
          sortRows={(rows) => sortPositions(rows, sort)}
          groupOf={(item) =>
            item.group_key && item.group_name
              ? { key: item.group_key, name: item.group_name }
              : null
          }
          mergeGroup={mergeOpen}
          renderRow={(item, visible, display) => (
            <PositionRow
              key={item.instrument_id}
              position={item}
              visibleColumns={visible}
              portfolioValue={portfolioValue}
              latestChangeDate={latestChangeDate}
              display={display}
              detailsHref={`${investmentPath(item)}?${walletQuery(selected === "all" ? undefined : Number(selected), sort)}`}
            />
          )}
          renderTotals={(rows, visible) => {
            const summary = summarizePositions(rows)
            const results = summarizePositionResults(rows)
            const totals: Partial<
              Record<PositionSort["field"], React.ReactNode>
            > = {
              acquisition_cost:
                summary.totalAcquisitionCost == null ? (
                  "Indisponível"
                ) : (
                  <Money value={summary.totalAcquisitionCost} currency="BRL" />
                ),
              market_value:
                summary.marketValue == null ? (
                  "Indisponível"
                ) : (
                  <Money value={summary.marketValue} currency="BRL" />
                ),
              portfolio_weight:
                portfolioValue != null && summary.marketValue != null ? (
                  <Percent
                    ratio={Number(summary.marketValue) / Number(portfolioValue)}
                    signed={false}
                  />
                ) : (
                  "Indisponível"
                ),
              economic_result: (
                <ResultChange
                  amount={results.result}
                  distributions={results.distributions}
                  currency="BRL"
                />
              ),
            }
            return (
              <TableRow>
                {visible.map((field) =>
                  field === "ticker" ? (
                    <TableHead key={field} scope="row">
                      Total
                    </TableHead>
                  ) : (
                    <TableCell key={field} className="text-right tabular-nums">
                      {totals[field] ?? (
                        <span className="sr-only">Sem total</span>
                      )}
                    </TableCell>
                  )
                )}
              </TableRow>
            )
          }}
        />
      )}
      <Dialog
        open={investmentOpen}
        onOpenChange={(open) => {
          if (!formPending) setInvestmentOpen(open)
        }}
      >
        <DialogContent
          className="max-h-[90vh] overflow-y-auto sm:max-w-3xl"
          initialFocus={focusTicker}
        >
          <InvestmentForm
            initialOverview={portfolio}
            onCancel={() => setInvestmentOpen(false)}
            onPendingChange={setFormPending}
            initialPortfolioId={formPortfolioId}
            initialAccountId={formAccountId}
            prefill={prefill?.segment === "listed" ? prefill : undefined}
            onComplete={() => {
              setInvestmentOpen(false)
              setSaved((count) => count + 1)
              void reloadAfterOperation()
            }}
          />
        </DialogContent>
      </Dialog>
      <Dialog
        open={fundOpen !== null}
        onOpenChange={(open) => {
          if (!open && !formPending) setFundOpen(null)
        }}
      >
        <DialogContent
          className="max-h-[90vh] overflow-y-auto sm:max-w-3xl"
          initialFocus={focusFund}
        >
          <FundMovementForm
            key={fundShown}
            product={fundShown}
            initialOverview={portfolio}
            initialPortfolioId={formPortfolioId}
            initialAccountId={formAccountId}
            prefill={
              prefill?.segment === "funds" && prefill.product === fundShown
                ? prefill
                : undefined
            }
            onCancel={() => setFundOpen(null)}
            onPendingChange={setFormPending}
            onComplete={() => {
              setFundOpen(null)
              setSaved((count) => count + 1)
              void reloadAfterOperation()
            }}
          />
        </DialogContent>
      </Dialog>
      <Dialog
        open={bondOpen}
        onOpenChange={(open) => {
          if (!open && !formPending) setBondOpen(false)
        }}
      >
        <DialogContent
          className="max-h-[90vh] overflow-y-auto sm:max-w-3xl"
          initialFocus={focusBond}
        >
          <BondMovementForm
            initialOverview={portfolio}
            initialPortfolioId={formPortfolioId}
            initialAccountId={formAccountId}
            prefill={
              prefill?.segment === "government-bonds" ? prefill : undefined
            }
            onCancel={() => setBondOpen(false)}
            onPendingChange={setFormPending}
            onComplete={() => {
              setBondOpen(false)
              setSaved((count) => count + 1)
              void reloadAfterOperation()
            }}
          />
        </DialogContent>
      </Dialog>
      <Dialog
        open={bankOpen}
        onOpenChange={(open) => {
          if (!open && !formPending) setBankOpen(false)
        }}
      >
        <DialogContent
          className="max-h-[90vh] overflow-y-auto sm:max-w-3xl"
          initialFocus={focusBank}
        >
          <BankMovementForm
            initialOverview={portfolio}
            initialPortfolioId={formPortfolioId}
            initialAccountId={formAccountId}
            prefill={
              prefill?.segment === "bank-securities" ? prefill : undefined
            }
            onCancel={() => setBankOpen(false)}
            onPendingChange={setFormPending}
            onComplete={() => {
              setBankOpen(false)
              setSaved((count) => count + 1)
              void reloadAfterOperation()
            }}
          />
        </DialogContent>
      </Dialog>
      <Dialog
        open={corporateOpen !== null}
        onOpenChange={(open) => {
          if (!open && !formPending) setCorporateOpen(null)
        }}
      >
        <DialogContent
          className="max-h-[90vh] overflow-y-auto sm:max-w-3xl"
          initialFocus={focusCorporate}
        >
          <CorporateMovementForm
            key={corporateShown}
            kind={corporateShown}
            initialOverview={portfolio}
            initialPortfolioId={formPortfolioId}
            initialAccountId={formAccountId}
            prefill={
              prefill?.segment === "corporate-debt" &&
              prefill.kind === corporateShown
                ? prefill
                : undefined
            }
            onCancel={() => setCorporateOpen(null)}
            onPendingChange={setFormPending}
            onComplete={() => {
              setCorporateOpen(null)
              setSaved((count) => count + 1)
              void reloadAfterOperation()
            }}
          />
        </DialogContent>
      </Dialog>
    </div>
  )
}
