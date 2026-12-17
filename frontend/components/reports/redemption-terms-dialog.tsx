"use client"

import { type FormEvent, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@/components/ui/input-group"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { FieldError } from "@/components/shared/field-input"
import { TradeDatePicker } from "@/components/shared/trade-date-picker"
import { useMovementSave } from "@/hooks/use-movement-form"
import type { LiquidityItem } from "@/lib/api"
import { apiErrorMessage } from "@/lib/api-error"
import { apiResult } from "@/lib/client"

const COUNTS = [
  { value: "true", label: "Dias úteis" },
  { value: "false", label: "Dias corridos" },
]
const MAX_DAYS = 3650
const FAILED = "Não foi possível salvar o prazo. Tente novamente."

function tomorrow() {
  const day = new Date()
  day.setDate(day.getDate() + 1)
  return day.toLocaleDateString("en-CA")
}

function days(text: string) {
  return /^\d{1,4}$/.test(text.trim()) && Number(text) <= MAX_DAYS
    ? Number(text)
    : null
}

/** The fields, as the fund's regulation says them. With one fund it is
 * named; among several, it is chosen first. */
export function RedemptionTermsForm({
  funds,
  onCancel,
  onPendingChange,
  onSaved,
}: {
  funds: LiquidityItem[]
  onCancel: () => void
  onPendingChange: (pending: boolean) => void
  onSaved: (fund: LiquidityItem) => void
}) {
  const only = funds.length === 1 ? funds[0] : null
  const form = useMovementSave<never>({})
  const [pending, setPending] = useState(false)
  const [fund, setFund] = useState(only)
  // The investor's own terms, being corrected; CVM's are not edited here.
  const typed = only?.terms_source === "user" ? only : null
  const [conversion, setConversion] = useState(
    typed?.conversion_days?.toString() ?? ""
  )
  const [payment, setPayment] = useState(typed?.days?.toString() ?? "")
  const [business, setBusiness] = useState(String(typed?.business_days ?? true))
  const [closed, setClosed] = useState(typed?.rule === "closed")
  const [closesOn, setClosesOn] = useState(typed?.closes_on ?? "")

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const conversionDays = days(conversion)
    const paymentDays = days(payment)
    const missing = `Informe os dias, de 0 a ${MAX_DAYS}.`
    const ready = form.check(event, {
      "terms-fund": !fund && "Escolha o fundo.",
      "terms-conversion": !closed && conversionDays === null && missing,
      "terms-payment": closed
        ? null
        : paymentDays === null
          ? missing
          : conversionDays !== null &&
            paymentDays < conversionDays &&
            "O pagamento não pode vir antes da cotização.",
    })
    if (!ready || !fund) return
    setPending(true)
    onPendingChange(true)
    try {
      const response = await apiResult(
        `/api/funds/${fund.instrument_id}/redemption-terms`,
        {
          method: "PUT",
          body: closed
            ? { closed, closes_on: closesOn || null }
            : {
                conversion_days: conversionDays,
                payment_days: paymentDays,
                business_days: business === "true",
              },
        }
      )
      if (response.ok) onSaved(fund)
      else form.setError(apiErrorMessage(response.body, FAILED))
    } catch {
      form.setError(FAILED)
    } finally {
      setPending(false)
      onPendingChange(false)
    }
  }

  const term = (
    id: string,
    name: string,
    label: string,
    value: string,
    onChange: (value: string) => void
  ) => (
    <div className="grid gap-2">
      <Label htmlFor={id}>{label}</Label>
      <InputGroup>
        <InputGroupAddon>
          <InputGroupText>D+</InputGroupText>
        </InputGroupAddon>
        <InputGroupInput
          id={id}
          name={name}
          inputMode="numeric"
          autoComplete="off"
          aria-required="true"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          {...form.invalid(id)}
        />
      </InputGroup>
      <FieldError id={id} message={form.problem(id)} />
    </div>
  )
  return (
    <form className="grid gap-6" {...form.formProps} onSubmit={submit}>
      <fieldset disabled={pending} className="grid min-w-0 gap-6">
        <div className="grid items-start gap-x-4 gap-y-6 sm:grid-cols-2">
          {only ? (
            <div className="grid gap-2 sm:col-span-2">
              <span className="text-sm leading-none font-medium">Fundo</span>
              <p>{only.name}</p>
            </div>
          ) : (
            <div className="grid gap-2 sm:col-span-2">
              <Label htmlFor="terms-fund">Fundo</Label>
              <Select
                name="instrument_id"
                value={fund ? String(fund.instrument_id) : null}
                items={funds.map((item) => ({
                  value: String(item.instrument_id),
                  label: item.name,
                }))}
                onValueChange={(value) =>
                  setFund(
                    funds.find(
                      (item) => String(item.instrument_id) === value
                    ) ?? null
                  )
                }
              >
                <SelectTrigger
                  id="terms-fund"
                  aria-required="true"
                  {...form.invalid("terms-fund", !fund)}
                  className="w-full"
                >
                  <SelectValue placeholder="Escolha o fundo" />
                </SelectTrigger>
                <SelectContent>
                  {funds.map((item) => (
                    <SelectItem
                      key={item.instrument_id}
                      value={String(item.instrument_id)}
                    >
                      {item.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <FieldError
                id="terms-fund"
                message={form.problem("terms-fund", !fund)}
              />
            </div>
          )}
          <div className="grid gap-1 sm:col-span-2">
            <div className="flex items-center gap-2">
              <input
                id="terms-closed"
                name="closed"
                type="checkbox"
                className="size-4 accent-primary"
                checked={closed}
                aria-describedby="terms-closed-help"
                onChange={(event) => setClosed(event.target.checked)}
              />
              <Label htmlFor="terms-closed">Fundo fechado, sem resgate</Label>
            </div>
            <p id="terms-closed-help" className="text-sm text-muted-foreground">
              O dinheiro volta no encerramento do fundo, como em muitos FIPs.
            </p>
          </div>
          {closed ? (
            <div className="grid gap-2">
              <Label htmlFor="terms-closes-on">Encerramento previsto</Label>
              <TradeDatePicker
                id="terms-closes-on"
                name="closes_on"
                calendar="any"
                future
                optional
                min={tomorrow()}
                minReason="O encerramento tem de ser depois de hoje."
                problem={form.problem("terms-closes-on")}
                describedBy="terms-closes-on-help"
                value={closesOn}
                onChange={setClosesOn}
              />
              <p
                id="terms-closes-on-help"
                className="text-sm text-muted-foreground"
              >
                Opcional. Sem ela, o fundo fica em “Sem resgate”.
              </p>
            </div>
          ) : (
            <>
              {term(
                "terms-conversion",
                "conversion_days",
                "Cotização",
                conversion,
                setConversion
              )}
              {term(
                "terms-payment",
                "payment_days",
                "Pagamento",
                payment,
                setPayment
              )}
              <div className="grid gap-2">
                <Label htmlFor="terms-count">Contagem</Label>
                <Select
                  name="business_days"
                  value={business}
                  items={COUNTS}
                  onValueChange={(value) => value && setBusiness(value)}
                >
                  <SelectTrigger id="terms-count" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {COUNTS.map((count) => (
                      <SelectItem key={count.value} value={count.value}>
                        {count.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </>
          )}
        </div>
        {form.error ? (
          <p role="alert" className="text-sm text-destructive">
            {form.error}
          </p>
        ) : null}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>
            Cancelar
          </Button>
          <Button type="submit">
            {pending ? "Salvando…" : "Salvar prazo"}
          </Button>
        </DialogFooter>
      </fieldset>
    </form>
  )
}

export function RedemptionTermsDialog({
  open,
  funds,
  onClose,
  onSaved,
  savedFocus,
}: {
  open: boolean
  /** Stays while the dialog plays its closing animation. */
  funds: LiquidityItem[]
  onClose: () => void
  onSaved: (fund: LiquidityItem) => void
  /** Takes the focus after a save: what opened the dialog may be gone. */
  savedFocus: () => HTMLElement | null
}) {
  const [pending, setPending] = useState(false)
  const saved = useRef(false)
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !pending) onClose()
      }}
    >
      <DialogContent
        className="max-h-[90vh] overflow-y-auto sm:max-w-lg"
        initialFocus={() =>
          document.getElementById(
            funds.length > 1
              ? "terms-fund"
              : funds[0]?.rule === "closed"
                ? "terms-closed"
                : "terms-conversion"
          )
        }
        finalFocus={() => {
          const done = saved.current
          saved.current = false
          return done ? savedFocus() : true
        }}
      >
        <DialogHeader>
          <DialogTitle>Prazo de resgate</DialogTitle>
          <DialogDescription>
            Como no regulamento, contado do pedido de resgate.
          </DialogDescription>
        </DialogHeader>
        <RedemptionTermsForm
          funds={funds}
          onCancel={onClose}
          onPendingChange={setPending}
          onSaved={(fund) => {
            saved.current = true
            onSaved(fund)
          }}
        />
      </DialogContent>
    </Dialog>
  )
}
