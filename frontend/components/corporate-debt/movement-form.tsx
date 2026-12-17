"use client"

import { MoneyText } from "@/components/shared/figure"
import { FormEvent, useRef, useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { Button } from "@/components/ui/button"
import { DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  lastWeekday,
  TradeDatePicker,
} from "@/components/shared/trade-date-picker"
import {
  CorporatePicker,
  type PickedTitle,
} from "@/components/corporate-debt/picker"
import {
  HoldingChoice,
  MovementFormError,
  MovementFormFooter,
  PlaceDialog,
  PlaceFields,
} from "@/components/shared/movement-form-fields"
import { useDebouncedLookup } from "@/hooks/use-debounced-lookup"
import { useDateCleared, useMovementForm } from "@/hooks/use-movement-form"
import { apiErrorMessage } from "@/lib/api-error"
import { historyDate } from "@/lib/investments/history"
import {
  isPlace,
  placesOf,
  settleChoice,
  type Place,
} from "@/lib/investments/movement-place"
import type {
  CorporateKind,
  CorporateMovement,
  CorporateSearchItem,
  PortfolioOverview,
  CorporateAvailable,
  CorporateQuote,
} from "@/lib/api"
import { api, apiResult } from "@/lib/client"
import { FieldInput } from "@/components/shared/field-input"
import type { RegisterLink } from "@/lib/investments/register-link"
import { usePrefilledPick } from "@/hooks/use-prefilled-pick"

type Kind = "purchase" | "sale" | "payment"
/** Where a title is held: a sale comes from one of them. */
export type CorporateHoldingChoice = Place
const FETCHING_PRICE = "Buscando o preço…"
const quantityFormat = new Intl.NumberFormat("pt-BR", {
  maximumFractionDigits: 8,
})
const SOURCES: Record<string, string> = {
  anbima: "Preço indicativo",
  curve: "PU na curva",
  cvm: "Valor por certificado",
}

/** A dialog with the form opens on the title, or on the date when the title
 * is the page's. */
export function focusCorporate() {
  return (
    document.getElementById("corporate-picker") ??
    document.getElementById("corporate-date")
  )
}

export function CorporateMovementForm({
  kind,
  initialOverview,
  initialPortfolioId,
  initialAccountId,
  initialTitle,
  holdings,
  movement,
  initialType,
  initialDate,
  prefill,
  onComplete,
  onCancel,
  onPendingChange,
}: {
  kind: CorporateKind
  initialOverview: PortfolioOverview
  initialPortfolioId?: number
  initialAccountId?: number
  /** The title of the detail page: chosen, and it cannot change. */
  initialTitle?: PickedTitle
  holdings?: CorporateHoldingChoice[]
  movement?: CorporateMovement
  /** A CRI or CRA payment typed from the statement, from the detail page. */
  initialType?: Kind
  initialDate?: string
  /** An address's fields (`/investments?register=corporate-debt&...`): the
   * form opens filled, the title picked, and still waits for its button. */
  prefill?: RegisterLink
  onComplete?: (saved: CorporateMovement) => void | Promise<void>
  onCancel?: () => void
  onPendingChange?: (pending: boolean) => void
}) {
  const { investmentMoney } = useMoney()
  const form = useMovementForm<CorporateMovement>({
    initialOverview,
    initialPortfolioId,
    initialAccountId,
    movementPlace: movement,
    editing: movement,
    onComplete,
    onPendingChange,
  })
  const { portfolioId, accountId } = form
  const [title, setTitle] = useState<PickedTitle | null>(initialTitle ?? null)
  const [type, setType] = useState<Kind>(
    movement
      ? movement.movement_type === "sale"
        ? "sale"
        : movement.movement_type === "purchase"
          ? "purchase"
          : "payment"
      : (initialType ??
          (prefill?.operation === "sell"
            ? "sale"
            : prefill?.operation === "payment"
              ? "payment"
              : "purchase"))
  )
  const [paymentKind, setPaymentKind] = useState<"interest" | "amortization">(
    movement
      ? movement.movement_type === "amortization"
        ? "amortization"
        : "interest"
      : (prefill?.payment ?? "interest")
  )
  const [day, setDay] = useState(
    movement?.movement_date ?? initialDate ?? prefill?.date ?? lastWeekday()
  )
  const [price, setPrice] = useState(
    movement?.unit_price ?? prefill?.price ?? ""
  )
  // The price's line is there from the start while it is on its way, so the
  // dialog does not grow when it arrives.
  const [priceHint, setPriceHint] = useState<string | null>(
    initialTitle && !movement && type !== "payment" ? FETCHING_PRICE : null
  )
  // A price the address brings is the investor's: no suggestion over it.
  const priceEdited = useRef(!!movement || !!prefill?.price)
  const [quantity, setQuantity] = useState(
    movement?.quantity ?? prefill?.quantity ?? ""
  )
  const [sellAll, setSellAll] = useState(false)
  const [available, setAvailable] = useState<{
    quantity: string
    value: string | null
  } | null>(null)
  const [fees, setFees] = useState(
    movement && Number(movement.fees) ? movement.fees : (prefill?.fees ?? "")
  )
  const [withholding, setWithholding] = useState(
    movement && Number(movement.withholding_tax) ? movement.withholding_tax : ""
  )
  const [iof, setIof] = useState(
    movement && Number(movement.iof) ? movement.iof : ""
  )
  const [taxEdited, setTaxEdited] = useState(!!movement)
  const [iofEdited, setIofEdited] = useState(!!movement)
  const [titleError, setTitleError] = useState<string | null>(null)
  const sale = type === "sale"
  const payment = type === "payment"
  const securitized = kind === "securitized"
  const heldOnly = sale && !initialTitle && !movement
  const fixed = heldOnly
    ? placesOf(title?.holdings)
    : (sale || payment) && !movement && holdings?.length
      ? holdings
      : null
  const chosenHolding = fixed?.find((item) =>
    isPlace(item, portfolioId, accountId)
  )
  const product = title?.product ?? (kind === "debenture" ? "DEB" : "CRI")
  const unitLabel = product === "DEB" ? "debêntures" : "certificados"

  function settle(choices: CorporateHoldingChoice[]) {
    form.setPlace(
      settleChoice(choices, (item) => isPlace(item, portfolioId, accountId))
    )
  }

  // The day's price (the curve, or a CRI's monthly value), unless typed.
  useDebouncedLookup(
    title && day && !payment ? `${kind}|${title.code}|${day}` : null,
    {
      // A price the investor typed stays, whatever the date.
      fetch: (signal) =>
        priceEdited.current
          ? null
          : apiResult<CorporateQuote>(
              `/api/corporate-debt/quote?kind=${kind}&code=${encodeURIComponent(title!.code)}&date=${day}`,
              { signal }
            ),
      apply: (response) => {
        if (!response || priceEdited.current) return
        const body = response.body
        if (!response.ok || !body?.suggested_price) {
          setPrice("")
          setPriceHint(
            apiErrorMessage(body, "Sem preço nesta data. Informe o da nota.")
          )
          return
        }
        setPrice(body.suggested_price)
        setPriceHint(
          `${SOURCES[body.source] ?? "Preço"} de ${historyDate(body.quote_date)}`
        )
      },
      // The investor can always type the price.
      failed: () =>
        setPriceHint((hint) => (hint === FETCHING_PRICE ? null : hint)),
    }
  )

  // A date left incomplete takes away the previous day's hint and what was
  // held, after the same pause the date's own error waits for.
  useDateCleared(day, () => {
    setPriceHint(null)
    setAvailable(null)
  })

  // What a sale can take that day and what it withholds; the units a payment
  // goes to. Until it arrives, its line says it is on its way, so the dialog
  // does not grow; when it cannot come, it goes.
  const availableAsked =
    (sale || payment) && !!title && !!day && !!portfolioId && !!accountId
  const availableKey = [title?.code, day, portfolioId, accountId].join("|")
  const [availableFailed, setAvailableFailed] = useState<string | null>(null)
  const availableComing =
    availableAsked && !available && availableFailed !== availableKey
  const availableQuery = (() => {
    if (!(sale || payment) || !title || !day || !portfolioId || !accountId)
      return null
    const query = new URLSearchParams({
      kind,
      code: title.code,
      date: day,
      portfolio_id: portfolioId,
      investment_account_id: accountId,
    })
    if (movement) query.set("movement_id", String(movement.id))
    if (sale && Number(price) > 0) {
      query.set("price", price)
      if (sellAll) query.set("sell_all", "true")
      else if (Number(quantity) > 0) query.set("quantity", quantity)
    }
    return query
  })()
  useDebouncedLookup(availableQuery?.toString() ?? null, {
    fetch: (signal) =>
      apiResult<CorporateAvailable>("/api/corporate-debt/available", {
        query: availableQuery!,
        signal,
      }),
    apply: (response) => {
      if (!response.ok || !response.body) {
        setAvailable(null)
        setAvailableFailed(availableKey)
        return
      }
      const body = response.body
      setAvailable({ quantity: body.quantity, value: body.value })
      setAvailableFailed(null)
      if (payment && !quantity && Number(body.quantity) > 0)
        setQuantity(String(Number(body.quantity)))
      if (sale && !taxEdited) setWithholding(body.tax ?? "")
      if (sale && !iofEdited) setIof(body.iof ?? "")
    },
    // Optional: the investor can type the quantity and the taxes.
    failed: () => setAvailableFailed(availableKey),
  })

  const units = sellAll
    ? available
      ? Number(available.quantity)
      : null
    : Number(quantity) > 0
      ? Number(quantity)
      : null
  const gross =
    units != null && Number(price) > 0 ? units * Number(price) : null
  const net =
    gross == null
      ? null
      : sale
        ? gross -
          (Number(withholding) || 0) -
          (Number(iof) || 0) -
          (Number(fees) || 0)
        : payment
          ? gross - (Number(withholding) || 0)
          : gross + (Number(fees) || 0)

  // The title the address names, picked as the investor would pick it.
  usePrefilledPick<CorporateSearchItem>(
    initialTitle || movement ? undefined : prefill?.asset,
    {
      search: async (signal) => {
        const query = new URLSearchParams({ kind })
        if (heldOnly) query.set("held", "true")
        else query.set("q", prefill?.asset ?? "")
        const result = await api<{
          ready?: boolean
          items: CorporateSearchItem[]
        }>(`/api/corporate-debt/search?${query}`, { signal })
        return heldOnly || result.ready !== false ? result.items : null
      },
      codes: (item) => [item.code, item.isin],
      names: (item) => [item.name],
      pick: (item) => chooseTitle(item, { keepPrice: !!prefill?.price }),
      missed: setTitleError,
    }
  )

  function chooseTitle(
    next: CorporateSearchItem,
    { keepPrice = false }: { keepPrice?: boolean } = {}
  ) {
    if (next.code !== title?.code && !keepPrice) {
      priceEdited.current = false
      setPrice("")
      setPriceHint(payment ? null : FETCHING_PRICE)
      setAvailable(null)
      setSellAll(false)
    }
    setTitle(next)
    setTitleError(null)
    if (heldOnly) settle(placesOf(next.holdings))
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (form.pending) return
    const ready = form.check(event, {
      "corporate-picker": !title && "Escolha o título pela busca.",
      "corporate-holding":
        title && fixed && !chosenHolding && "Escolha a plataforma.",
      "corporate-quantity":
        !sellAll &&
        !(Number(quantity) > 0) &&
        `Informe a quantidade de ${unitLabel}.`,
    })
    if (!ready || !title) return
    await form.save({
      path: "/api/corporate-debt/movements",
      body: {
        portfolio_id: Number(portfolioId),
        investment_account_id: Number(accountId),
        kind,
        code: title.code,
        movement_type: payment ? paymentKind : type,
        movement_date: day,
        unit_price: price,
        quantity: sellAll ? null : quantity,
        sell_all: sellAll,
        fees: payment ? "0" : (Number(fees) || 0).toFixed(2),
        withholding_tax:
          sale || payment ? (Number(withholding) || 0).toFixed(2) : "0",
        iof: sale ? (Number(iof) || 0).toFixed(2) : "0",
      },
      invalid: "Confira os campos: data, preço e quantidade devem ser válidos.",
      failed: "Não foi possível salvar a operação.",
    })
  }

  const taxHelp = (edited: boolean) =>
    edited
      ? "Como no extrato da plataforma."
      : "Estimado pelo Cotinga. Ajuste se o extrato trouxer outro valor."
  const canPay = securitized && !!initialTitle
  return (
    <div className="grid w-full max-w-3xl gap-4">
      <header className="grid gap-1">
        <DialogTitle>
          {movement
            ? "Editar operação"
            : kind === "debenture"
              ? "Registrar operação em debênture"
              : "Registrar operação em CRI ou CRA"}
        </DialogTitle>
        <DialogDescription>
          {movement
            ? "Corrija os dados desta operação. A posição será recalculada."
            : kind === "debenture"
              ? "Compras e vendas. Juros, amortizações e vencimento entram sozinhos."
              : "Compras e vendas. O valor e os pagamentos entram sozinhos, uma vez por mês; o pagamento que faltar, informe pelo extrato."}
        </DialogDescription>
      </header>
      <form className="grid gap-6" {...form.formProps} onSubmit={submit}>
        <fieldset
          disabled={form.pending || form.dialogPending}
          className="grid min-w-0 gap-6"
        >
          <Tabs
            value={type}
            onValueChange={(value) => {
              const next = value as Kind
              setType(next)
              setSellAll(false)
              setAvailable(null)
              priceEdited.current = !!movement || next === "payment"
              // The price is asked again unless the title goes, the edit
              // keeps its own or a payment is typed from the statement.
              const kept = !(next === "sale" && !initialTitle && !movement)
              setPriceHint(
                kept && title && !movement && next !== "payment"
                  ? FETCHING_PRICE
                  : null
              )
              if (next === "payment") setPrice("")
              if (next === "sale" && !initialTitle && !movement) {
                setTitle(null)
                setPrice("")
                form.setPlace(null)
              } else if (next !== "purchase" && !movement && holdings?.length) {
                settle(holdings)
              } else if (next === "purchase" && fixed) {
                form.resetPlace()
              }
            }}
          >
            <TabsList aria-label="Tipo de operação">
              <TabsTrigger value="purchase" disabled={!!movement}>
                Compra
              </TabsTrigger>
              <TabsTrigger value="sale" disabled={!!movement}>
                Venda
              </TabsTrigger>
              {canPay || payment ? (
                <TabsTrigger value="payment" disabled={!!movement}>
                  Pagamento
                </TabsTrigger>
              ) : null}
            </TabsList>
          </Tabs>
          <div className="grid items-start gap-x-4 gap-y-6 sm:grid-cols-2">
            <CorporatePicker
              id="corporate-picker"
              kind={kind}
              value={title}
              onChange={(item) => chooseTitle(item)}
              error={titleError ?? form.problem("corporate-picker", !title)}
              locked={!!initialTitle || !!movement}
              held={heldOnly}
            />
            {fixed ? (
              <HoldingChoice
                id="corporate-holding"
                form={form}
                choices={fixed}
                chosen={chosenHolding}
                onChoose={(next) => {
                  form.setPlace(next)
                  setAvailable(null)
                  setSellAll(false)
                }}
              />
            ) : null}
            <div className="grid gap-2">
              <Label htmlFor="corporate-date">
                {payment ? "Data do pagamento" : "Data da operação"}
              </Label>
              <TradeDatePicker
                id="corporate-date"
                problem={form.problem("corporate-date")}
                name="movement_date"
                calendar="ANBIMA"
                value={day}
                onChange={(value) => {
                  // The hint and what is held stay until the new day's
                  // arrive, so the form does not jump while the date is typed.
                  if (value !== day) priceEdited.current = payment
                  setDay(value)
                }}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="corporate-price">
                {payment ? "Valor por certificado" : "Preço unitário"}
              </Label>
              <FieldInput
                form={form}
                id="corporate-price"
                name="unit_price"
                type="number"
                inputMode="decimal"
                min="0.00000001"
                step="any"
                required
                value={price}
                aria-describedby={
                  priceHint ? "corporate-price-hint" : undefined
                }
                onChange={(event) => {
                  priceEdited.current = true
                  setPriceHint(null)
                  setPrice(event.target.value)
                }}
              />
              {priceHint ? (
                <p
                  id="corporate-price-hint"
                  className="text-sm text-muted-foreground"
                >
                  {priceHint}
                </p>
              ) : null}
            </div>
            <div className="grid gap-2">
              <Label htmlFor="corporate-quantity">
                Quantidade de {unitLabel}
              </Label>
              <FieldInput
                form={form}
                id="corporate-quantity"
                name="quantity"
                type="number"
                inputMode="decimal"
                min="0.00000001"
                step="any"
                required={!sellAll}
                value={
                  sellAll && available
                    ? String(Number(available.quantity))
                    : quantity
                }
                readOnly={sellAll}
                aria-describedby={
                  (sale || payment) && (available || availableComing)
                    ? "corporate-available"
                    : undefined
                }
                onChange={(event) => {
                  setSellAll(false)
                  setQuantity(event.target.value)
                }}
              />
              {(sale || payment) && available ? (
                <div
                  id="corporate-available"
                  className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground"
                >
                  <span>
                    {Number(available.quantity) > 0
                      ? `Em carteira: ${quantityFormat.format(Number(available.quantity))} ${unitLabel}${available.value != null && sale ? ` (${investmentMoney(available.value, "BRL")})` : ""}`
                      : `Nenhum título em carteira nesta data.`}
                  </span>
                  {sale && Number(available.quantity) > 0 ? (
                    <Button
                      type="button"
                      variant="link"
                      size="sm"
                      className="h-auto p-0"
                      aria-pressed={sellAll}
                      onClick={() => setSellAll(!sellAll)}
                    >
                      {sellAll ? "Informar quantidade" : "Vender tudo"}
                    </Button>
                  ) : null}
                </div>
              ) : availableComing ? (
                <p
                  id="corporate-available"
                  className="text-sm text-muted-foreground"
                >
                  Buscando quantidade em carteira…
                </p>
              ) : null}
            </div>
            {payment ? (
              <div className="grid gap-2">
                <Label htmlFor="corporate-payment-kind">Pagamento</Label>
                <Select
                  name="movement_type"
                  value={paymentKind}
                  items={[
                    { value: "interest", label: "Juros" },
                    { value: "amortization", label: "Amortização" },
                  ]}
                  onValueChange={(value) =>
                    setPaymentKind(value as "interest" | "amortization")
                  }
                >
                  <SelectTrigger id="corporate-payment-kind" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="interest">Juros</SelectItem>
                    <SelectItem value="amortization">Amortização</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            ) : null}
            {payment ? null : (
              <div className="grid gap-2">
                <Label htmlFor="corporate-fees">Custos</Label>
                <FieldInput
                  form={form}
                  id="corporate-fees"
                  name="fees"
                  type="number"
                  inputMode="decimal"
                  min="0"
                  step="0.01"
                  value={fees}
                  onChange={(event) => setFees(event.target.value)}
                />
              </div>
            )}
            {sale || payment ? (
              <div className="grid gap-2">
                <Label htmlFor="corporate-withholding">IR retido</Label>
                <FieldInput
                  form={form}
                  id="corporate-withholding"
                  name="withholding_tax"
                  type="number"
                  inputMode="decimal"
                  min="0"
                  step="0.01"
                  value={withholding}
                  aria-describedby="corporate-withholding-help"
                  onChange={(event) => {
                    setTaxEdited(true)
                    setWithholding(event.target.value)
                  }}
                />
                <p
                  id="corporate-withholding-help"
                  className="text-sm text-muted-foreground"
                >
                  {payment
                    ? "Em branco, o Cotinga estima (CRI e CRA são isentos para pessoa física)."
                    : taxHelp(taxEdited)}
                </p>
              </div>
            ) : null}
            {sale ? (
              <div className="grid gap-2">
                <Label htmlFor="corporate-iof">IOF</Label>
                <FieldInput
                  form={form}
                  id="corporate-iof"
                  name="iof"
                  type="number"
                  inputMode="decimal"
                  min="0"
                  step="0.01"
                  value={iof}
                  onChange={(event) => {
                    setIofEdited(true)
                    setIof(event.target.value)
                  }}
                />
              </div>
            ) : null}
            {fixed ? null : <PlaceFields idPrefix="corporate" form={form} />}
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
              <dt className="text-sm text-muted-foreground">
                {sale || payment ? "Valor líquido" : "Desembolso total"}
              </dt>
              <dd className="mt-1 text-lg font-medium tabular-nums">
                <MoneyText
                  text={net != null ? investmentMoney(net, "BRL") : "—"}
                />
              </dd>
            </div>
          </dl>
          <MovementFormError form={form} />
          <MovementFormFooter
            form={form}
            editing={!!movement}
            action={
              payment
                ? "Registrar pagamento"
                : sale
                  ? "Registrar venda"
                  : "Registrar compra"
            }
            onCancel={onCancel}
          />
        </fieldset>
      </form>
      <PlaceDialog form={form} />
    </div>
  )
}
