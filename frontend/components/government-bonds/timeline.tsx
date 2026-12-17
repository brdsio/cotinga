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
import type { GovernmentBondDetails, BondEvent, BondMovement } from "@/lib/api"
import {
  distinctNames,
  movementActionsId,
  operationActions,
} from "@/lib/investments/action-names"
import { historyDate } from "@/lib/investments/history"
import { bonds } from "@/lib/government-bonds/format"

type Row =
  | { kind: "movement"; date: string; movement: BondMovement }
  | { kind: "event"; date: string; event: BondEvent }

const eventNames: Record<BondEvent["kind"], string> = {
  coupon: "Cupom de juros",
  installment: "Parcela",
  maturity: "Vencimento",
  custody: "Taxa de custódia",
}

/** Purchases, sales and the Treasury's payments, newest first. */
export function BondTimeline({
  data,
  accountName,
  onEdit,
  onDelete,
  onEditCoupon,
}: {
  data: GovernmentBondDetails
  accountName: (id: number) => string
  onEdit: (movement: BondMovement) => void
  onDelete: (movement: BondMovement) => void
  onEditCoupon: (event: BondEvent, movement: BondMovement) => void
}) {
  const { investmentMoney } = useMoney()
  const closing = new Set(
    data.history.events
      .filter((event) => event.position_closed && event.trade_id)
      .map((event) => event.trade_id)
  )
  const rows: Row[] = [
    ...data.movements
      // A typed coupon shows as its payment.
      .filter((movement) => movement.movement_type !== "coupon")
      .map((movement): Row => ({
        kind: "movement",
        date: movement.movement_date,
        movement,
      })),
    ...data.events.map((event): Row => ({
      kind: "event",
      date: event.date,
      event,
    })),
  ].sort((a, b) => b.date.localeCompare(a.date))
  const actionWhat = (movement: BondMovement) =>
    movement.movement_type === "coupon"
      ? `do cupom de juros de ${data.name}`
      : `${movement.movement_type === "sale" ? "da venda" : "da compra"} de ${bonds(movement.quantity)} ${data.name}`
  const actionNames = distinctNames(
    rows.flatMap((row) => {
      const movement =
        row.kind === "movement"
          ? row.movement
          : data.movements.find((m) => m.id === row.event.movement_id)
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
        let movement: BondMovement | undefined
        let coupon: BondEvent | undefined
        if (row.kind === "movement") {
          movement = row.movement
          const sale = movement.movement_type === "sale"
          key = `movement:${movement.id}`
          symbol = sale ? "sell" : "buy"
          label = `${sale ? "Venda" : "Compra"} de ${bonds(movement.quantity)} a ${investmentMoney(movement.unit_price, "BRL", true)}`
          details = [
            historyDate(movement.movement_date),
            accountName(movement.investment_account_id),
            sale &&
              Number(movement.withholding_tax) > 0 &&
              `IR retido de ${investmentMoney(movement.withholding_tax, "BRL")}`,
            sale &&
              Number(movement.iof) > 0 &&
              `IOF de ${investmentMoney(movement.iof, "BRL")}`,
            sale &&
              Number(movement.fees) > 0 &&
              `taxa de custódia de ${investmentMoney(movement.fees, "BRL")}`,
            closing.has(movement.id) && "Posição zerada",
          ]
          amount = movement.amount
          if (sale && Number(movement.net_amount) !== Number(movement.amount))
            net = movement.net_amount
        } else {
          const event = row.event
          key = `${event.kind}:${event.date}:${event.portfolio_id}:${event.investment_account_id}`
          symbol = event.kind
          const typed =
            event.movement_id != null
              ? data.movements.find((m) => m.id === event.movement_id)
              : undefined
          if (typed) {
            movement = typed
            coupon = event
          }
          label =
            event.kind === "custody"
              ? "Taxa de custódia da B3"
              : event.kind === "maturity"
                ? `Vencimento de ${bonds(event.quantity)} a ${investmentMoney(event.unit_value, "BRL", true)}`
                : `${eventNames[event.kind]} de ${investmentMoney(event.unit_value, "BRL", true)} por título · ${bonds(event.quantity)}`
          details = [
            historyDate(event.date),
            accountName(event.investment_account_id),
            event.kind === "custody" && "cobrança semestral",
            Number(event.tax) > 0 &&
              `IR ${typed && Number(typed.withholding_tax) > 0 ? "retido" : "estimado"} de ${investmentMoney(event.tax, "BRL")}`,
            event.kind !== "custody" &&
              Number(event.custody) > 0 &&
              `taxa de custódia de ${investmentMoney(event.custody, "BRL")}`,
            event.kind === "coupon" &&
              event.source === "computed" &&
              "valor fixo do Prefixado",
            event.source === "user" && "valor do extrato",
            event.source === "estimated" && "valor estimado pelo último preço",
            event.kind === "maturity" && "Posição zerada",
          ]
          amount = event.kind === "custody" ? event.custody : event.gross
          if (
            event.kind !== "custody" &&
            Number(event.net) !== Number(event.gross)
          )
            net = event.net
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
                {investmentMoney(amount, "BRL")}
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
                  <DropdownMenuItem
                    onClick={() =>
                      coupon
                        ? onEditCoupon(coupon, movement!)
                        : onEdit(movement!)
                    }
                  >
                    {coupon ? "Editar cupom" : "Editar operação"}
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    variant="destructive"
                    onClick={() => onDelete(movement!)}
                  >
                    {coupon ? "Excluir cupom" : "Excluir operação"}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            ) : (
              // The Treasury's payments are computed, not recorded: nothing to edit.
              <span className="size-9 shrink-0" aria-hidden="true" />
            )}
          </li>
        )
      })}
    </ul>
  )
}
