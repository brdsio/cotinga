"use client"

import { useId } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { AlertTriangle } from "lucide-react"
import { TableCell, TableRow } from "@/components/ui/table"
import type { Position } from "@/lib/api"
import {
  groupRowProps,
  rowClassName,
  PositionNameCell,
  type PositionTableColumn,
  type RowDisplay,
} from "@/components/investments/positions-data-table"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { MetricGrid } from "@/components/shared/metric-grid"
import {
  positionQuote,
  summarizePositionResults,
  summarizePositions,
  type PositionSort,
} from "@/lib/investments/position-summary"
import { quoteReference } from "@/lib/investments/quote-reference"
import { investmentPercent } from "@/lib/investments/format"
import {
  Money,
  Percent,
  ResultChange,
  resultDetail,
} from "@/components/shared/figure"
import { historyDate } from "@/lib/investments/history"

export const openColumns: PositionTableColumn<PositionSort["field"]>[] = [
  { field: "ticker", label: "Ativo" },
  { field: "daily_change_percentage", label: "Var. dia" },
  { field: "market_value", label: "Valor atual" },
  { field: "economic_result", label: "Resultado" },
  { field: "portfolio_weight", label: "% da carteira" },
]

export function PositionRow({
  position,
  detailsHref,
  portfolioValue,
  latestChangeDate = null,
  visibleColumns = openColumns.map((column) => column.field),
  display,
}: {
  position: Position
  detailsHref: string
  /** A group's row, or one of its titles under it. */
  display?: RowDisplay
  portfolioValue: string | null
  /** Data mais recente de variação entre as posições: o último pregão. */
  visibleColumns?: PositionSort["field"][]
  latestChangeDate?: string | null
}) {
  const { investmentMoney } = useMoney()
  const visible = new Set(visibleColumns)
  const referenceId = useId()
  const changeId = useId()
  const changeDate = position.daily_change_date
    ? historyDate(position.daily_change_date)
    : null
  const quote = positionQuote(position)
  // Funds and bank titles on the curve: no average price, no unit price line.
  const fund =
    position.asset_class === "fund" || position.asset_class === "private_credit"
  const pending = position.sync.status === "pending"
  const syncing = position.sync.status === "syncing"
  const busy = pending || syncing
  // ISO dates compare correctly as strings. A row still updating is not
  // marked: its change is about to arrive, and the "em dd/mm" line would
  // come and go while the entry refresh runs.
  const staleChange =
    !busy &&
    latestChangeDate != null &&
    position.daily_change_date != null &&
    position.daily_change_date < latestChangeDate
  const failed = position.sync.status === "error"
  const detail = `Falha ao atualizar: ${position.sync.last_error ?? "erro não informado"}`
  const reference = quoteReference(position)
  const weight =
    portfolioValue != null &&
    Number(portfolioValue) > 0 &&
    quote.marketValue != null
      ? Number(quote.marketValue) / Number(portfolioValue)
      : null
  return (
    <TableRow
      // A group's row stands for several investments: no id of its own.
      data-instrument-id={
        display?.kind === "group" ? undefined : position.instrument_id
      }
      {...groupRowProps(display, rowClassName)}
    >
      {visible.has("ticker") ? (
        // A fund's name runs longer than a ticker: it wraps.
        <PositionNameCell
          href={detailsHref}
          label={position.ticker}
          memberLabel={position.group_member_name}
          display={display}
        />
      ) : null}
      {visible.has("daily_change_percentage") ? (
        <TableCell className="text-right tabular-nums">
          {position.daily_change_percentage == null ? (
            // Bought today, for one: no earlier value to compare.
            position.daily_change_applies ? (
              "Indisponível"
            ) : (
              <>
                <span aria-hidden="true">—</span>
                <span className="sr-only">Sem valor anterior</span>
              </>
            )
          ) : changeDate ? (
            <Tooltip>
              <TooltipTrigger
                aria-describedby={changeId}
                render={
                  <span
                    tabIndex={0}
                    className="rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  />
                }
              >
                {investmentPercent(position.daily_change_percentage, 1)}
              </TooltipTrigger>
              <TooltipContent id={changeId} role="tooltip">
                Variação de{" "}
                {investmentPercent(position.daily_change_percentage)} em{" "}
                {changeDate}, em relação ao fechamento anterior
              </TooltipContent>
            </Tooltip>
          ) : (
            <Percent ratio={position.daily_change_percentage} />
          )}
          {changeDate && staleChange ? (
            <span className="mt-0.5 block text-sm text-muted-foreground">
              em {changeDate}
            </span>
          ) : null}
        </TableCell>
      ) : null}
      {visible.has("market_value") ? (
        <TableCell className="text-right tabular-nums">
          <span className="block font-medium">
            {quote.price != null && quote.marketValue != null ? (
              <Money value={quote.marketValue} currency={position.currency} />
            ) : (
              "Indisponível"
            )}
          </span>
          {/* Funds skip the quota line; it shows only while the quota is missing. */}
          {fund && quote.price != null ? null : (
            <span className="mt-0.5 inline-flex items-center justify-end gap-2 text-sm text-muted-foreground">
              {quote.price != null ? (
                <Tooltip>
                  <TooltipTrigger
                    aria-describedby={referenceId}
                    render={
                      <span
                        tabIndex={0}
                        className="rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      />
                    }
                  >
                    {investmentMoney(quote.price, position.currency, true)}
                  </TooltipTrigger>
                  <TooltipContent id={referenceId} role="tooltip">
                    {investmentMoney(quote.price, position.currency, true)}.{" "}
                    {reference.label}. {reference.detail}
                  </TooltipContent>
                </Tooltip>
              ) : pending ? (
                "Não importada"
              ) : syncing ? (
                "Atualizando…"
              ) : (
                "Indisponível"
              )}
              {/* An update on its way has no mark here: the line under the
                  title says what is being updated. Only a failure is marked. */}
              {failed ? (
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <span
                        tabIndex={0}
                        role="img"
                        aria-label={detail}
                        className="text-destructive"
                      >
                        <AlertTriangle
                          aria-hidden="true"
                          className="size-3.5"
                        />
                      </span>
                    }
                  />
                  <TooltipContent role="tooltip">{detail}</TooltipContent>
                </Tooltip>
              ) : null}
            </span>
          )}
        </TableCell>
      ) : null}
      {visible.has("economic_result") ? (
        <TableCell className="text-right tabular-nums">
          <ResultChange
            amount={position.economic_result ?? null}
            distributions={position.distributions_accounted}
            currency={position.currency}
          />
        </TableCell>
      ) : null}
      {visible.has("portfolio_weight") ? (
        <TableCell className="text-right tabular-nums">
          {weight == null ? (
            "Indisponível"
          ) : (
            <Percent ratio={weight} signed={false} />
          )}
        </TableCell>
      ) : null}
    </TableRow>
  )
}

export function PositionSummary({
  positions,
  percentage,
}: {
  positions: Position[]
  /** Time-weighted, before IR, of these positions together. */
  percentage: string | null
}) {
  const summary = summarizePositions(positions)
  // Unquoted only because their quotes are still on their way.
  const fetching = positions.filter((position) => {
    const quote = positionQuote(position)
    return (
      (quote.price == null || quote.marketValue == null) &&
      ["pending", "syncing"].includes(position.sync.status)
    )
  }).length
  const results = summarizePositionResults(positions)
  const metrics = [
    {
      label: "Valor atual",
      value:
        summary.marketValue == null ? (
          "Indisponível"
        ) : (
          <Money value={summary.marketValue} currency="BRL" />
        ),
    },
    {
      label: "Valor investido",
      value:
        summary.totalAcquisitionCost == null ? (
          "Indisponível"
        ) : (
          <Money value={summary.totalAcquisitionCost} currency="BRL" />
        ),
    },
    {
      label: "Resultado",
      value: (
        <ResultChange
          amount={results.result}
          distributions={results.distributions}
          currency="BRL"
        />
      ),
      detail: resultDetail(
        results.result != null ? percentage : null,
        results.distributions
      ),
    },
    {
      label: "Proventos",
      value:
        results.distributions == null ? (
          "Indisponível"
        ) : (
          <Money value={results.distributions} currency="BRL" />
        ),
    },
  ]
  return (
    <section aria-label="Resumo financeiro" className="grid min-w-0 gap-4">
      <MetricGrid metrics={metrics} />
      {positions.some((position) => position.currency !== "BRL") ? (
        <p className="text-sm text-muted-foreground">
          Resumo em BRL indisponível: há posições em outras moedas e não há
          conversão cambial disponível.
        </p>
      ) : summary.excluded > 0 ? (
        <p className="text-sm text-muted-foreground">
          {fetching === summary.excluded
            ? `Buscando a cotação de ${fetching} ${fetching === 1 ? "posição" : "posições"}`
            : `${summary.excluded} ${summary.excluded === 1 ? "posição sem cotação" : "posições sem cotação"}`}
          . Valor atual parcial; participação na carteira indisponível.
        </p>
      ) : null}
    </section>
  )
}
