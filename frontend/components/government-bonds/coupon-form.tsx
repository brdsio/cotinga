"use client"

import { MoneyText } from "@/components/shared/figure"
import { FormEvent, useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { Button } from "@/components/ui/button"
import { DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { FieldInput } from "@/components/shared/field-input"
import { useMovementSave } from "@/hooks/use-movement-form"
import { historyDate } from "@/lib/investments/history"
import type { BondMovement } from "@/lib/api"

const bondQuantity = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 8,
})

/** The coupon to type: one the Treasury's file lacks, or one typed before. */
export type CouponTarget = {
  date: string
  portfolioId: number
  accountId: number
  quantity: string
  movement?: BondMovement
}

/**
 * A coupon of the statement: the Treasury publishes the amount per bond only
 * from 2012. The bonds held come from the history; the investor types the
 * amount per bond and the IR withheld.
 */
export function BondCouponForm({
  code,
  name,
  target,
  accountName,
  onComplete,
  onCancel,
  onPendingChange,
}: {
  code: string
  name: string
  target: CouponTarget
  accountName: (id: number) => string
  onComplete: () => void | Promise<void>
  onCancel: () => void
  onPendingChange?: (pending: boolean) => void
}) {
  const { investmentMoney } = useMoney()
  const movement = target.movement
  const [price, setPrice] = useState(movement?.unit_price ?? "")
  const [withholding, setWithholding] = useState(
    movement && Number(movement.withholding_tax) ? movement.withholding_tax : ""
  )
  const form = useMovementSave<BondMovement>({
    editing: movement,
    onComplete,
    onPendingChange,
  })
  const { pending, error } = form
  const quantity = Number(target.quantity)
  const gross = Number(price) > 0 ? quantity * Number(price) : null
  const net = gross == null ? null : gross - (Number(withholding) || 0)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (form.pending) return
    const ready = form.check(event, {
      "coupon-price":
        !(Number(price) > 0) && "Informe o valor do cupom por título.",
    })
    if (!ready) return
    await form.save({
      path: "/api/government-bonds/movements",
      body: {
        portfolio_id: target.portfolioId,
        investment_account_id: target.accountId,
        code,
        movement_type: "coupon",
        movement_date: target.date,
        unit_price: price,
        quantity: target.quantity,
        withholding_tax: (Number(withholding) || 0).toFixed(2),
      },
      invalid: "Não foi possível salvar o cupom.",
      failed: "Não foi possível salvar o cupom.",
      // A coupon moves no price: the status line has nothing new to follow.
      marketData: false,
    })
  }

  return (
    <div className="grid w-full gap-4">
      <header className="grid gap-1">
        <DialogTitle>
          {movement ? "Editar cupom" : "Informar cupom"}
        </DialogTitle>
        <DialogDescription>
          {[name, accountName(target.accountId), historyDate(target.date)].join(
            " · "
          )}
        </DialogDescription>
      </header>
      <form className="grid gap-6" {...form.formProps} onSubmit={submit}>
        <fieldset disabled={pending} className="grid min-w-0 gap-6">
          <p className="text-sm text-muted-foreground">
            O Tesouro só publica o valor dos cupons a partir de 2012. Informe o
            do extrato da plataforma, para {bondQuantity.format(quantity)}{" "}
            {quantity === 1 ? "título" : "títulos"} em carteira nessa data.
          </p>
          <div className="grid items-start gap-x-4 gap-y-6 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="coupon-price">Valor por título</Label>
              <FieldInput
                form={form}
                id="coupon-price"
                name="unit_price"
                type="number"
                inputMode="decimal"
                min="0.000001"
                step="any"
                required
                value={price}
                onChange={(event) => setPrice(event.target.value)}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="coupon-withholding">IR retido</Label>
              <FieldInput
                form={form}
                id="coupon-withholding"
                name="withholding_tax"
                type="number"
                inputMode="decimal"
                min="0"
                step="0.01"
                value={withholding}
                aria-describedby="coupon-withholding-help"
                onChange={(event) => setWithholding(event.target.value)}
              />
              <p
                id="coupon-withholding-help"
                className="text-sm text-muted-foreground"
              >
                Em branco, o Cotinga estima pela tabela regressiva.
              </p>
            </div>
          </div>
          <dl className="grid grid-cols-2 gap-x-4 border-t pt-4">
            <div>
              <dt className="text-sm text-muted-foreground">Valor bruto</dt>
              <dd className="mt-1 text-lg font-medium tabular-nums">
                <MoneyText
                  text={gross != null ? investmentMoney(gross, "BRL") : "—"}
                />
              </dd>
            </div>
            <div>
              <dt className="text-sm text-muted-foreground">Valor líquido</dt>
              <dd className="mt-1 text-lg font-medium tabular-nums">
                <MoneyText
                  text={net != null ? investmentMoney(net, "BRL") : "—"}
                />
              </dd>
            </div>
          </dl>
          {error ? (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          ) : null}
          <div className="-mx-4 -mb-4 flex flex-col-reverse gap-2 rounded-b-xl border-t bg-muted/50 p-4 sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={onCancel}
            >
              Cancelar
            </Button>
            <Button type="submit" disabled={pending}>
              {pending
                ? "Salvando…"
                : movement
                  ? "Salvar alterações"
                  : "Salvar cupom"}
            </Button>
          </div>
        </fieldset>
      </form>
    </div>
  )
}
