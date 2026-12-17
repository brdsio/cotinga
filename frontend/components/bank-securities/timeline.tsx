"use client"

import { useHiddenValues, useMoney } from "@/components/shell/hidden-values"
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
import type { BankSecurityDetails, BankMovement } from "@/lib/api"
import {
  distinctNames,
  movementActionsId,
  operationActions,
} from "@/lib/investments/action-names"
import { historyDate } from "@/lib/investments/history"
import { movementNames } from "@/lib/bank-securities/format"

type Row =
  | { kind: "movement"; date: string; movement: BankMovement }
  | {
      kind: "maturity"
      date: string
      maturity: BankSecurityDetails["maturities"][0]
    }

export function BankTimeline({
  data,
  accountName,
  onEdit,
  onDelete,
}: {
  data: BankSecurityDetails
  accountName: (id: number) => string
  onEdit: (movement: BankMovement) => void
  onDelete: (movement: BankMovement) => void
}) {
  const { investmentMoney } = useMoney()
  const hidden = useHiddenValues()
  const rows: Row[] = [
    ...data.movements.map((movement): Row => ({
      kind: "movement",
      date: movement.movement_date,
      movement,
    })),
    ...data.maturities.map((maturity): Row => ({
      kind: "maturity",
      date: maturity.date,
      maturity,
    })),
  ].sort((a, b) => b.date.localeCompare(a.date))
  // A title has no quantity: the amount tells its operations apart, as on
  // the row, and stays out of the name while the values are hidden.
  const actionWhat = (movement: BankMovement) => {
    const what = {
      application: "da aplicação",
      redemption: "do resgate",
      full_redemption: "do resgate total",
    }[movement.movement_type]
    return `${what}${hidden ? "" : ` de ${investmentMoney(movement.amount, "BRL")}`} em ${data.name}`
  }
  const actionNames = distinctNames(
    rows.flatMap((row) => {
      const movement = row.kind === "movement" ? row.movement : undefined
      if (!movement) return []
      return [
        {
          key: String(movement.id),
          name: operationActions({
            what: actionWhat(movement),
            date: historyDate(row.date),
            account: accountName(movement.investment_account_id),
          }),
        },
      ]
    })
  )
  return (
    <ul className="divide-y">
      {rows.map((row) => {
        let key: string
        let symbol: string
        let label: string
        let details: (string | null | false)[]
        let amount: string
        let net: string | null = null
        let movement: BankMovement | undefined
        if (row.kind === "movement") {
          movement = row.movement
          const out = movement.movement_type !== "application"
          key = `movement:${movement.id}`
          symbol = out ? "sell" : "buy"
          label = movementNames[movement.movement_type]
          details = [
            historyDate(movement.movement_date),
            accountName(movement.investment_account_id),
            out &&
              Number(movement.withholding_tax) > 0 &&
              `IR retido de ${investmentMoney(movement.withholding_tax, "BRL")}`,
            out &&
              Number(movement.iof) > 0 &&
              `IOF de ${investmentMoney(movement.iof, "BRL")}`,
            movement.movement_type === "full_redemption" && "Posição zerada",
          ]
          amount = movement.amount
          if (out && Number(movement.net_amount) !== Number(movement.amount))
            net = movement.net_amount
        } else {
          const event = row.maturity
          key = `maturity:${event.date}:${event.portfolio_id}:${event.investment_account_id}`
          symbol = "maturity"
          label = "Vencimento"
          details = [
            historyDate(event.date),
            accountName(event.investment_account_id),
            Number(event.tax) > 0 &&
              `IR estimado de ${investmentMoney(event.tax, "BRL")}`,
            Number(event.iof) > 0 &&
              `IOF estimado de ${investmentMoney(event.iof, "BRL")}`,
            "valor na curva",
            "Posição zerada",
          ]
          amount = event.gross
          if (Number(event.net) !== Number(event.gross)) net = event.net
        }
        return (
          <li
            key={key}
            data-movement-id={movement?.id}
            className="flex min-w-0 items-center gap-2"
          >
            <svg
              viewBox="-12 -12 24 24"
              className="size-5 shrink-0"
              aria-hidden="true"
            >
              <InvestmentEventSymbol type={symbol} />
            </svg>
            <div className="grid min-w-0 flex-1 gap-1 py-3 text-sm">
              <span className="min-w-0 font-medium">{label}</span>
              <span className="text-muted-foreground">
                {details.filter(Boolean).join(" · ")}
              </span>
            </div>
            <span className="grid shrink-0 gap-1 text-right text-sm tabular-nums">
              <span className="font-medium">
                <MoneyText text={investmentMoney(amount, "BRL")} />
              </span>
              {net != null ? (
                <span className="text-muted-foreground">
                  Líquido {investmentMoney(net, "BRL")}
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
                  <DropdownMenuItem onClick={() => onEdit(movement!)}>
                    Editar operação
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    variant="destructive"
                    onClick={() => onDelete(movement!)}
                  >
                    Excluir operação
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            ) : (
              // The maturity is computed, not recorded: nothing to edit.
              <span className="size-9 shrink-0" aria-hidden="true" />
            )}
          </li>
        )
      })}
    </ul>
  )
}
