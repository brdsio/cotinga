"use client"

import { useMoney } from "@/components/shell/hidden-values"
import { MoreHorizontal } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { InvestmentEventSymbol } from "@/components/investments/event-marker"
import { MoneyText } from "@/components/shared/figure"
import type { FundDetails, FundMovement } from "@/lib/api"
import { movementLabel, regimeLabels, quotas } from "@/lib/funds/format"
import {
  distinctNames,
  movementActionsId,
  operationActions,
} from "@/lib/investments/action-names"
import { historyDate, type InvestmentEvent } from "@/lib/investments/history"
import { taxRate } from "@/lib/investments/format"

/** Movements and come-cotas, newest first, as the investment history. */
export function FundTimeline({
  data,
  accountName,
  onEdit,
  onDelete,
}: {
  data: FundDetails
  accountName: (id: number) => string
  onEdit: (movement: FundMovement) => void
  onDelete: (movement: FundMovement) => void
}) {
  const { investmentMoney } = useMoney()
  const events = data.history.events as (InvestmentEvent & {
    rate?: string | null
    tax_regime?: string | null
    pension_plan?: string | null
  })[]
  const plan = data.product === "pension" ? "plano" : "fundo"
  const actionNames = distinctNames(
    data.history.events.flatMap((event) => {
      const movement = data.movements.find((m) => m.id === event.trade_id)
      if (!movement) return []
      const what =
        movement.movement_type === "redemption"
          ? `do resgate de ${quotas(movement.quantity)} do ${plan}`
          : `${plan === "plano" ? "do aporte" : "da aplicação"} de ${quotas(movement.quantity)} no ${plan}`
      return [
        {
          key: String(movement.id),
          name: operationActions({
            what: `${what} ${data.name}`,
            date: historyDate(movement.movement_date),
            account: accountName(movement.investment_account_id),
          }),
        },
      ]
    })
  )
  return (
    <ul className="divide-y">
      {events.map((event) => {
        const movement = data.movements.find((m) => m.id === event.trade_id)
        const comeCotas = event.type === "come_cotas"
        const label = movement
          ? `${movementLabel(movement.movement_type, data.product)} de ${quotas(movement.quantity)} a ${investmentMoney(movement.quota, "BRL", true)}`
          : `Come-cotas de ${quotas(event.quantity ?? "0")} a ${investmentMoney(event.unit_price ?? "0", "BRL", true)}`
        const details = [
          historyDate(event.date),
          event.investment_account_id
            ? accountName(event.investment_account_id)
            : null,
          movement?.pension_plan,
          movement?.movement_type === "subscription" && movement.tax_regime
            ? regimeLabels[movement.tax_regime]
            : null,
          movement && Number(movement.withholding_tax) > 0
            ? `IR retido de ${investmentMoney(movement.withholding_tax, "BRL")}`
            : null,
          movement && Number(movement.iof) > 0
            ? `IOF de ${investmentMoney(movement.iof, "BRL")}`
            : null,
          comeCotas && event.rate
            ? `${taxRate(event.rate)} sobre o rendimento`
            : null,
          event.position_closed ? "Posição zerada" : null,
        ]
          .filter(Boolean)
          .join(" · ")
        return (
          <li
            key={event.id}
            data-movement-id={movement?.id}
            className="flex min-w-0 items-center gap-2"
          >
            <svg
              viewBox="-12 -12 24 24"
              className="size-5 shrink-0"
              aria-hidden="true"
            >
              <InvestmentEventSymbol type={event.type} />
            </svg>
            <div className="grid min-w-0 flex-1 gap-1 py-3 text-sm">
              <span className="min-w-0 font-medium">{label}</span>
              <span className="text-muted-foreground">{details}</span>
            </div>
            <span className="grid shrink-0 gap-1 text-right text-sm tabular-nums">
              <span className="font-medium">
                <MoneyText text={investmentMoney(event.amount ?? "0", "BRL")} />
              </span>
              {movement?.movement_type === "redemption" &&
              Number(movement.net_amount) !== Number(movement.amount) ? (
                <span className="text-muted-foreground">
                  Líquido {investmentMoney(movement.net_amount, "BRL")}
                </span>
              ) : null}
            </span>
            {movement ? (
              <DropdownMenu>
                <DropdownMenuTrigger
                  render={
                    <Button
                      id={movementActionsId(movement.id)}
                      variant="ghost"
                      size="icon"
                      aria-label={actionNames.get(String(movement.id))}
                    >
                      <MoreHorizontal />
                    </Button>
                  }
                />
                <DropdownMenuContent
                  align="end"
                  className="w-max min-w-48 [&_[role=menuitem]]:whitespace-nowrap"
                >
                  <DropdownMenuItem onClick={() => onEdit(movement)}>
                    Editar movimentação
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    variant="destructive"
                    onClick={() => onDelete(movement)}
                  >
                    Excluir movimentação
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            ) : (
              // Come-cotas is calculated, not recorded: nothing to edit.
              <span className="size-9 shrink-0" aria-hidden="true" />
            )}
          </li>
        )
      })}
    </ul>
  )
}
