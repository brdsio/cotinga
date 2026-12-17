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
import type {
  CorporateDebtDetails,
  CorporateMovement,
  CorporatePayment,
} from "@/lib/api"
import {
  corporateUnits,
  corporateQuantity,
  movementNames,
} from "@/lib/corporate-debt/format"
import {
  distinctNames,
  movementActionsId,
  operationActions,
} from "@/lib/investments/action-names"
import { historyDate } from "@/lib/investments/history"

const PAYMENT_SOURCES: Record<string, string | null> = {
  snd: null,
  cvm: null,
  user: "valor do extrato",
  estimated: "valor estimado",
}

type Row =
  | { kind: "movement"; date: string; movement: CorporateMovement }
  | { kind: "payment"; date: string; payment: CorporatePayment }

export function CorporateTimeline({
  data,
  accountName,
  onEdit,
  onDelete,
}: {
  data: CorporateDebtDetails
  accountName: (id: number) => string
  onEdit: (movement: CorporateMovement) => void
  onDelete: (movement: CorporateMovement) => void
}) {
  const { investmentMoney } = useMoney()
  const units = (value: string) =>
    `${corporateQuantity.format(Number(value))} ${corporateUnits(data.product, Number(value))}`
  const rows: Row[] = [
    ...data.movements
      // A typed payment shows as its payment.
      .filter(
        (m) => m.movement_type === "purchase" || m.movement_type === "sale"
      )
      .map((movement): Row => ({
        kind: "movement",
        date: movement.movement_date,
        movement,
      })),
    ...data.payments.map((payment): Row => ({
      kind: "payment",
      date: payment.date,
      payment,
    })),
  ].sort((a, b) => b.date.localeCompare(a.date))
  const actionWhat = (movement: CorporateMovement) =>
    movement.movement_type === "interest"
      ? `dos juros de ${data.name}`
      : movement.movement_type === "amortization"
        ? `da amortização de ${data.name}`
        : `${movement.movement_type === "sale" ? "da venda" : "da compra"} de ${units(movement.quantity)} ${data.name}`
  const actionNames = distinctNames(
    rows.flatMap((row) => {
      const movement =
        row.kind === "movement"
          ? row.movement
          : data.movements.find((m) => m.id === row.payment.movement_id)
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
        let movement: CorporateMovement | undefined
        if (row.kind === "movement") {
          movement = row.movement
          const sale = movement.movement_type === "sale"
          key = `movement:${movement.id}`
          symbol = sale ? "sell" : "buy"
          label = `${movementNames[movement.movement_type]} de ${units(movement.quantity)} a ${investmentMoney(movement.unit_price, "BRL", true)}`
          details = [
            historyDate(movement.movement_date),
            accountName(movement.investment_account_id),
            sale &&
              Number(movement.withholding_tax) > 0 &&
              `IR retido de ${investmentMoney(movement.withholding_tax, "BRL")}`,
            sale &&
              Number(movement.iof) > 0 &&
              `IOF de ${investmentMoney(movement.iof, "BRL")}`,
          ]
          amount = movement.amount
          if (Number(movement.net_amount) !== Number(movement.amount))
            net = movement.net_amount
        } else {
          const payment = row.payment
          key = `${payment.kind}:${payment.date}:${payment.portfolio_id}:${payment.investment_account_id}:${payment.movement_id ?? ""}`
          const closing =
            payment.kind === "maturity" || payment.kind === "redemption"
          symbol = closing ? "maturity" : "coupon"
          movement =
            payment.movement_id != null
              ? data.movements.find((m) => m.id === payment.movement_id)
              : undefined
          label = `${payment.label} de ${investmentMoney(payment.unit_value, "BRL", true)} por título · ${units(payment.quantity)}`
          details = [
            historyDate(payment.date),
            accountName(payment.investment_account_id),
            Number(payment.tax) > 0 &&
              `IR ${payment.source === "user" ? "retido" : "estimado"} de ${investmentMoney(payment.tax, "BRL")}`,
            PAYMENT_SOURCES[payment.source] ?? null,
            closing && "Posição zerada",
          ]
          amount = payment.gross
          if (Number(payment.net) !== Number(payment.gross)) net = payment.net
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
              // Payments that came with the data are computed: nothing to edit.
              <span className="size-9 shrink-0" aria-hidden="true" />
            )}
          </li>
        )
      })}
    </ul>
  )
}
