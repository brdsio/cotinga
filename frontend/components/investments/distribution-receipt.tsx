"use client"

import { MoneyText } from "@/components/shared/figure"
import { useState, type FormEvent } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { apiErrorMessage, validationMessage } from "@/lib/api-error"
import { historyDate, type InvestmentEvent } from "@/lib/investments/history"
import { instrumentUnit } from "@/lib/investments/terminology"
import {
  receiptInputValue,
  subtractReceiptValues,
} from "@/lib/investments/receipt-values"
import { apiResult } from "@/lib/client"

export function DistributionReceipt({
  event,
  onComplete,
  currency = "BRL",
  accounts = [],
  open: controlledOpen,
  onOpenChange,
  subtitle,
  instrumentType,
}: {
  event: InvestmentEvent
  onComplete: () => Promise<void>
  currency?: string
  accounts?: { id: number; name: string }[]
  open?: boolean
  onOpenChange?: (open: boolean) => void
  subtitle?: string
  instrumentType?: string | null
}) {
  const { investmentMoney } = useMoney()
  const [localOpen, setLocalOpen] = useState(false)
  const open = controlledOpen ?? localOpen
  const setOpen = (value: boolean) => {
    setLocalOpen(value)
    onOpenChange?.(value)
  }
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [version] = useState(event.receipt_version ?? 0)
  const suggestedReceiptDate =
    event.recognition_basis === "ex_date_convention"
      ? ""
      : (event.received_date ?? event.payment_date ?? "")
  const accountOptions = accounts.map((account) => ({
    value: String(account.id),
    label: account.name,
  }))
  const isDividend = event.type === "dividend"
  const [gross, setGross] = useState(
    receiptInputValue(
      event.actual_gross_amount ??
        event.gross_amount ??
        event.calculated_gross_amount ??
        ""
    )
  )
  const [tax, setTax] = useState(
    receiptInputValue(
      event.withholding ??
        (event.manual_override ? null : event.calculated_withholding) ??
        ""
    )
  )
  const simpleDividend = isDividend && Number(tax || 0) === 0
  const [net, setNet] = useState(subtractReceiptValues(gross, tax || "0"))
  const calculatedNet = subtractReceiptValues(gross, tax || "0")
  const invalidTax = gross !== "" && calculatedNet === ""
  function updateAmounts(nextGross: string, nextTax: string) {
    setGross(nextGross)
    setTax(nextTax)
    const nextNet = subtractReceiptValues(nextGross, nextTax || "0")
    if (nextNet !== "") setNet(nextNet)
    setFieldErrors({})
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (pending) return
    if (invalidTax || !gross || !net) {
      // In "Mais detalhes", already open for its error.
      document.getElementById("receipt-tax")?.focus()
      return
    }
    const fields = new FormData(e.currentTarget)
    setPending(true)
    setError(null)
    setFieldErrors({})
    try {
      const response = await apiResult(
        `/api/corporate-actions/${event.action_id}/receipts`,
        {
          method: "POST",
          body: {
            portfolio_id: event.portfolio_id,
            investment_account_id: event.investment_account_id,
            credited_date: fields.get("credited_date") || null,
            net_amount: net,
            gross_amount: gross || null,
            withholding: tax || null,
            note: fields.get("note") || null,
            receipt_account_id: Number(
              fields.get("receipt_account_id") ||
                event.receipt_account_id ||
                event.investment_account_id
            ),
            version,
          },
        }
      )
      if (!response.ok) {
        const result = response.body as { detail?: unknown } | null
        const detail = result?.detail
        if (Array.isArray(detail))
          setFieldErrors(
            Object.fromEntries(
              detail.map((item: { loc: string[]; msg: string }) => [
                item.loc.at(-1),
                validationMessage(item.msg),
              ])
            )
          )
        setError(apiErrorMessage(result, "Confira a data e o valor recebido."))
        return
      }
      await onComplete()
      setOpen(false)
    } catch {
      setError("Não foi possível salvar o recebimento. Tente novamente.")
    } finally {
      setPending(false)
    }
  }
  const taxField = (
    <div className="grid gap-2">
      <Label htmlFor="receipt-tax">Imposto de renda retido</Label>
      <Input
        id="receipt-tax"
        name="withholding"
        type="number"
        inputMode="decimal"
        min="0"
        max={gross || undefined}
        step="0.00000001"
        placeholder="0,00"
        required={event.type === "jcp"}
        value={tax}
        onChange={(e) => updateAmounts(gross, e.target.value)}
        aria-invalid={invalidTax || !!fieldErrors.withholding}
        aria-describedby={
          invalidTax || fieldErrors.withholding
            ? "receipt-tax-help receipt-tax-error"
            : "receipt-tax-help"
        }
      />
      <p id="receipt-tax-help" className="text-sm text-muted-foreground">
        {event.tax_treatment === "estimated"
          ? "Estimativa automática. Ajuste se o valor descontado no extrato for diferente."
          : "Informe o valor descontado no pagamento, conforme o extrato da corretora."}
      </p>
      {invalidTax || fieldErrors.withholding ? (
        <p id="receipt-tax-error" className="text-sm text-destructive">
          {fieldErrors.withholding ??
            "O imposto deve estar entre zero e o valor bruto, com até 8 casas decimais."}
        </p>
      ) : null}
    </div>
  )
  if (event.eligible_quantity == null || Number(event.eligible_quantity) <= 0)
    return null
  return (
    <>
      {controlledOpen === undefined ? (
        <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
          Editar recebimento
        </Button>
      ) : null}
      <Dialog
        open={open}
        onOpenChange={(value) => {
          if (!pending) setOpen(value)
        }}
      >
        <DialogContent
          className="max-h-[90vh] overflow-y-auto"
          finalFocus={() => {
            document.getElementById(`event-actions-${event.id}`)?.focus()
            return false
          }}
        >
          <form className="grid gap-5" onSubmit={submit}>
            <DialogHeader>
              <DialogTitle>Editar recebimento</DialogTitle>
              <DialogDescription>
                {subtitle ??
                  `${event.eligible_quantity} ${instrumentUnit(instrumentType, Number(event.eligible_quantity) !== 1)}`}
              </DialogDescription>
            </DialogHeader>
            <fieldset disabled={pending} className="grid gap-4">
              <div className="grid gap-2">
                <Label htmlFor="receipt-gross">
                  {simpleDividend ? "Valor recebido" : "Rendimento bruto"}
                </Label>
                <Input
                  id="receipt-gross"
                  name="gross_amount"
                  type="number"
                  inputMode="decimal"
                  min="0.00000001"
                  step="0.00000001"
                  required
                  value={gross}
                  onChange={(e) => updateAmounts(e.target.value, tax)}
                  aria-invalid={!!fieldErrors.gross_amount}
                  aria-describedby={
                    fieldErrors.gross_amount ? "receipt-gross-error" : undefined
                  }
                />
                {fieldErrors.gross_amount ? (
                  <p
                    id="receipt-gross-error"
                    className="text-sm text-destructive"
                  >
                    {fieldErrors.gross_amount}
                  </p>
                ) : null}
              </div>
              {!isDividend ? taxField : null}
              {!simpleDividend ? (
                // As in the event detail: a plain label/value row under a rule.
                <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-4 border-t pt-3 text-sm">
                  <span
                    id="receipt-net-label"
                    className="text-muted-foreground"
                  >
                    Valor líquido
                  </span>
                  <output
                    id="receipt-net"
                    aria-labelledby="receipt-net-label"
                    htmlFor="receipt-gross receipt-tax"
                    aria-live="polite"
                    className="text-right tabular-nums"
                  >
                    <MoneyText
                      text={investmentMoney(
                        net || null,
                        event.currency ?? currency
                      )}
                    />
                  </output>
                </div>
              ) : null}
              <details
                className="text-sm"
                open={
                  isDividend && (invalidTax || !!fieldErrors.withholding)
                    ? true
                    : undefined
                }
              >
                <summary className="w-fit cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  Mais detalhes
                </summary>
                <div className="mt-3 grid gap-4">
                  {isDividend ? taxField : null}
                  <div className="grid gap-2">
                    <Label htmlFor="receipt-date">Data do recebimento</Label>
                    <Input
                      id="receipt-date"
                      name="credited_date"
                      type="date"
                      max={new Date().toLocaleDateString("en-CA")}
                      defaultValue={suggestedReceiptDate}
                      aria-invalid={!!fieldErrors.credited_date}
                      aria-describedby={
                        [
                          !suggestedReceiptDate && "receipt-date-help",
                          fieldErrors.credited_date && "receipt-date-error",
                        ]
                          .filter(Boolean)
                          .join(" ") || undefined
                      }
                    />
                    {!suggestedReceiptDate ? (
                      <p
                        id="receipt-date-help"
                        className="text-sm text-muted-foreground"
                      >
                        Não foi possível identificar a data do recebimento.
                        Confira no extrato da corretora e informe a data.
                      </p>
                    ) : null}
                    {fieldErrors.credited_date ? (
                      <p
                        id="receipt-date-error"
                        className="text-sm text-destructive"
                      >
                        {fieldErrors.credited_date}
                      </p>
                    ) : null}
                  </div>
                  {accounts.length > 1 ? (
                    <div className="grid gap-2">
                      <Label htmlFor="receipt-account">
                        Conta de recebimento
                      </Label>
                      <Select
                        name="receipt_account_id"
                        defaultValue={String(
                          event.receipt_account_id ??
                            event.investment_account_id
                        )}
                        items={accountOptions}
                      >
                        <SelectTrigger id="receipt-account" className="w-full">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {accountOptions.map((option) => (
                            <SelectItem key={option.value} value={option.value}>
                              {option.label}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                  ) : null}
                  <div className="grid gap-2">
                    <Label htmlFor="receipt-note">Observação (opcional)</Label>
                    <Input
                      id="receipt-note"
                      name="note"
                      maxLength={1000}
                      defaultValue={event.note ?? ""}
                    />
                  </div>
                  {fieldErrors.net_amount ? (
                    <p className="text-sm text-destructive">
                      {fieldErrors.net_amount}
                    </p>
                  ) : null}
                  {event.ex_date ? (
                    <p className="text-muted-foreground">
                      Data-ex: {historyDate(event.ex_date)}
                    </p>
                  ) : null}
                </div>
              </details>
            </fieldset>
            {error ? (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            ) : null}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={pending}
                onClick={() => setOpen(false)}
              >
                Cancelar
              </Button>
              <Button type="submit" disabled={pending}>
                {pending ? "Salvando…" : "Salvar recebimento"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  )
}
