"use client"

import { MoneyText } from "@/components/shared/figure"
import { FormEvent, useRef, useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { Button } from "@/components/ui/button"
import { DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  lastWeekday,
  TradeDatePicker,
} from "@/components/shared/trade-date-picker"
import {
  BondPicker,
  type PickedBond,
} from "@/components/government-bonds/picker"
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
  BondMovement,
  BondSearchItem,
  PortfolioOverview,
  BondAvailable,
  BondQuote,
} from "@/lib/api"
import { api, apiResult } from "@/lib/client"
import { FieldInput } from "@/components/shared/field-input"
import type { RegisterLink } from "@/lib/investments/register-link"
import { usePrefilledPick } from "@/hooks/use-prefilled-pick"

type Kind = "purchase" | "sale"
/** Where bonds are held: a sale comes from one of them. */
export type Holding = Place
const FETCHING_PRICE = "Buscando o preço no Tesouro…"
const labels: Record<Kind, string> = { purchase: "Compra", sale: "Venda" }
// The Treasury sells hundredths of a bond.
const bondQuantity = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 8,
})

/** A dialog with the form opens on the bond, or on the date when the bond
 * is the page's and cannot change. */
export function focusBond() {
  return (
    document.getElementById("bond-picker") ??
    document.getElementById("bond-date")
  )
}

export function BondMovementForm({
  initialOverview,
  initialPortfolioId,
  initialAccountId,
  initialBond,
  holdings,
  movement,
  prefill,
  onComplete,
  onCancel,
  onPendingChange,
}: {
  initialOverview: PortfolioOverview
  initialPortfolioId?: number
  initialAccountId?: number
  /** The bond of the detail page: chosen, and it cannot change. */
  initialBond?: PickedBond
  /** On the detail page: where the bonds are held. A sale goes to one of
   * them, with its platform fixed. */
  holdings?: Holding[]
  movement?: BondMovement
  /** An address's fields (`/investments?register=government-bonds&...`):
   * the form opens filled, the bond picked, and still waits for its button. */
  prefill?: RegisterLink
  onComplete?: (saved: BondMovement) => void | Promise<void>
  onCancel?: () => void
  onPendingChange?: (pending: boolean) => void
}) {
  const { investmentMoney } = useMoney()
  const form = useMovementForm<BondMovement>({
    initialOverview,
    initialPortfolioId,
    initialAccountId,
    movementPlace: movement,
    editing: movement,
    onComplete,
    onPendingChange,
  })
  const { portfolioId, accountId } = form
  const [bond, setBond] = useState<PickedBond | null>(initialBond ?? null)
  const [type, setType] = useState<Kind>(
    movement
      ? movement.movement_type === "sale"
        ? "sale"
        : "purchase"
      : prefill?.operation === "sell"
        ? "sale"
        : "purchase"
  )
  const [day, setDay] = useState(
    movement?.movement_date ?? prefill?.date ?? lastWeekday()
  )
  const [price, setPrice] = useState(
    movement?.unit_price ?? prefill?.price ?? ""
  )
  // The price's line is there from the start while the Treasury's is on its
  // way, so the dialog does not grow when it arrives.
  const [priceHint, setPriceHint] = useState<string | null>(
    initialBond && !movement ? FETCHING_PRICE : null
  )
  // A price the address brings is the investor's: the Treasury's does not
  // replace it.
  const priceEdited = useRef(!!movement || !!prefill?.price)
  const [quantity, setQuantity] = useState(
    movement?.quantity ?? prefill?.quantity ?? ""
  )
  const [sellAll, setSellAll] = useState(false)
  const [available, setAvailable] = useState<{
    quantity: string
    value: string | null
  } | null>(null)
  const [withholding, setWithholding] = useState(
    movement && Number(movement.withholding_tax) ? movement.withholding_tax : ""
  )
  const [iof, setIof] = useState(
    movement && Number(movement.iof) ? movement.iof : ""
  )
  // What was saved or came in the address: the costs of a purchase, or the
  // custody fee of a sale. Each side keeps its own.
  const savedFees =
    movement && Number(movement.fees) ? movement.fees : (prefill?.fees ?? "")
  const [costs, setCosts] = useState(type === "purchase" ? savedFees : "")
  const [custody, setCustody] = useState(type === "sale" ? savedFees : "")
  // IR, IOF and the custody fee follow the estimate until the investor
  // types them; an edit keeps what was saved.
  const [taxEdited, setTaxEdited] = useState(!!movement)
  const [iofEdited, setIofEdited] = useState(!!movement)
  const [custodyEdited, setCustodyEdited] = useState(
    !!movement || (type === "sale" && !!prefill?.fees)
  )
  const [bondError, setBondError] = useState<string | null>(null)
  const sale = type === "sale"
  // A sale from the menu picks among the bonds held, and only where they are.
  const heldOnly = sale && !initialBond && !movement
  const fixed = heldOnly
    ? placesOf(bond?.holdings)
    : sale && !movement && holdings?.length
      ? holdings
      : null
  const chosenHolding = fixed?.find((item) =>
    isPlace(item, portfolioId, accountId)
  )

  function settle(choices: Holding[]) {
    form.setPlace(
      settleChoice(choices, (item) => isPlace(item, portfolioId, accountId))
    )
  }

  // The Treasury's price of the day (buy or sell), unless the investor typed one.
  useDebouncedLookup(bond && day ? `${bond.code}|${day}|${sale}` : null, {
    // A price the investor typed stays, whatever the date.
    fetch: (signal) =>
      priceEdited.current
        ? null
        : apiResult<BondQuote>(
            `/api/government-bonds/quote?code=${encodeURIComponent(bond!.code)}&date=${day}&side=${sale ? "sell" : "buy"}`,
            { signal }
          ),
    apply: (response) => {
      if (!response || priceEdited.current) return
      const body = response.body
      if (!response.ok || !body?.suggested_price) {
        setPrice("")
        setPriceHint(
          apiErrorMessage(
            body,
            "O Tesouro não vendia este título nesta data. Informe o preço do extrato."
          )
        )
        return
      }
      setPrice(body.suggested_price)
      setPriceHint(
        `Preço de ${sale ? "venda" : "compra"} de ${historyDate(body.quote_date)} no Tesouro`
      )
    },
    // The investor can always type the price.
    failed: () =>
      setPriceHint((hint) => (hint === FETCHING_PRICE ? null : hint)),
  })

  // A date left incomplete takes away the previous day's hint and what was
  // available, after the same pause the date's own error waits for.
  useDateCleared(day, () => {
    setPriceHint(null)
    setAvailable(null)
  })

  // What a sale can take that day, for "Vender tudo", and what it withholds.
  const availableQuery = (() => {
    if (!sale || !bond || !day || !portfolioId || !accountId) return null
    const query = new URLSearchParams({
      code: bond.code,
      date: day,
      portfolio_id: portfolioId,
      investment_account_id: accountId,
    })
    if (movement) query.set("movement_id", String(movement.id))
    if (Number(price) > 0) {
      query.set("price", price)
      if (sellAll) query.set("sell_all", "true")
      else if (Number(quantity) > 0) query.set("quantity", quantity)
    }
    return query
  })()
  useDebouncedLookup(availableQuery?.toString() ?? null, {
    fetch: (signal) =>
      apiResult<BondAvailable>("/api/government-bonds/available", {
        query: availableQuery!,
        signal,
      }),
    apply: (response) => {
      if (!response.ok || !response.body) {
        setAvailable(null)
        return
      }
      const body = response.body
      setAvailable({ quantity: body.quantity, value: body.value })
      if (!taxEdited) setWithholding(body.tax ?? "")
      if (!iofEdited) setIof(body.iof ?? "")
      if (!custodyEdited) setCustody(body.custody ?? "")
    },
    // Optional: the investor can type the quantity and the taxes.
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
          (Number(custody) || 0)
        : gross + (Number(costs) || 0)

  // The bond the address names, picked as the investor would pick it.
  usePrefilledPick<BondSearchItem>(
    initialBond || movement ? undefined : prefill?.asset,
    {
      search: async (signal) => {
        const result = await api<{ ready?: boolean; items: BondSearchItem[] }>(
          heldOnly
            ? "/api/government-bonds/search?held=true"
            : `/api/government-bonds/search?q=${encodeURIComponent(prefill?.asset ?? "")}`,
          { signal }
        )
        return heldOnly || result.ready !== false ? result.items : null
      },
      codes: (item) => [item.code],
      names: (item) => [item.name],
      pick: (item) => chooseBond(item, { keepPrice: !!prefill?.price }),
      missed: setBondError,
    }
  )

  function chooseBond(
    next: BondSearchItem,
    { keepPrice = false }: { keepPrice?: boolean } = {}
  ) {
    if (next.code !== bond?.code && !keepPrice) {
      priceEdited.current = false
      setPrice("")
      setPriceHint(FETCHING_PRICE)
      setAvailable(null)
      setSellAll(false)
    }
    setBond(next)
    setBondError(null)
    if (heldOnly) settle(placesOf(next.holdings))
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (form.pending) return
    const ready = form.check(event, {
      "bond-picker": !bond && "Escolha o título pela busca.",
      "bond-holding":
        bond && fixed && !chosenHolding && "Escolha a plataforma.",
      "bond-quantity":
        !sellAll &&
        !(Number(quantity) > 0) &&
        "Informe a quantidade de títulos.",
    })
    if (!ready || !bond) return
    await form.save({
      path: "/api/government-bonds/movements",
      body: {
        portfolio_id: Number(portfolioId),
        investment_account_id: Number(accountId),
        code: bond.code,
        movement_type: type,
        movement_date: day,
        unit_price: price,
        quantity: sellAll ? null : quantity,
        sell_all: sellAll,
        fees: (Number(sale ? custody : costs) || 0).toFixed(2),
        withholding_tax: sale ? (Number(withholding) || 0).toFixed(2) : "0",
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
  return (
    <div className="grid w-full max-w-3xl gap-4">
      <header className="grid gap-1">
        <DialogTitle>
          {movement
            ? "Editar operação"
            : "Registrar operação no Tesouro Direto"}
        </DialogTitle>
        <DialogDescription>
          {movement
            ? "Corrija os dados desta operação. A posição será recalculada."
            : "Compras e vendas de títulos públicos. Cupons, parcelas e vencimento entram sozinhos, pelos dados do Tesouro."}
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
              priceEdited.current = !!movement
              // The other side's price is on its way (none to wait for
              // when the bond is chosen again or the edit keeps its own).
              const kept = !(next === "sale" && !initialBond && !movement)
              setPriceHint(kept && bond && !movement ? FETCHING_PRICE : null)
              // A sale from the menu starts from the bonds held.
              if (next === "sale" && !initialBond && !movement) {
                setBond(null)
                setPrice("")
                form.setPlace(null)
              } else if (next === "sale" && !movement && holdings?.length) {
                // On the detail page: only where the bonds are held.
                settle(holdings)
              } else if (next === "purchase" && fixed) {
                form.resetPlace()
              }
            }}
          >
            <TabsList aria-label="Tipo de operação">
              <TabsTrigger value="purchase">Compra</TabsTrigger>
              <TabsTrigger value="sale">Venda</TabsTrigger>
            </TabsList>
          </Tabs>
          <div className="grid items-start gap-x-4 gap-y-6 sm:grid-cols-2">
            <BondPicker
              id="bond-picker"
              value={bond}
              onChange={(item) => chooseBond(item)}
              error={bondError ?? form.problem("bond-picker", !bond)}
              locked={!!initialBond}
              held={heldOnly}
            />
            {fixed ? (
              <HoldingChoice
                id="bond-holding"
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
              <Label htmlFor="bond-date">Data da operação</Label>
              <TradeDatePicker
                id="bond-date"
                problem={form.problem("bond-date")}
                name="movement_date"
                value={day}
                onChange={(value) => {
                  // The hint and what is available stay until the new day's
                  // arrive, so the form does not jump while the date is typed.
                  if (value !== day) priceEdited.current = false
                  setDay(value)
                }}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="bond-price">Preço unitário</Label>
              <FieldInput
                form={form}
                id="bond-price"
                name="unit_price"
                type="number"
                inputMode="decimal"
                min="0.01"
                step="any"
                required
                value={price}
                aria-describedby={priceHint ? "bond-price-hint" : undefined}
                onChange={(event) => {
                  priceEdited.current = true
                  setPriceHint(null)
                  setPrice(event.target.value)
                }}
              />
              {priceHint ? (
                <p
                  id="bond-price-hint"
                  className="text-sm text-muted-foreground"
                >
                  {priceHint}
                </p>
              ) : null}
            </div>
            <div className="grid gap-2">
              <Label htmlFor="bond-quantity">Quantidade de títulos</Label>
              <FieldInput
                form={form}
                id="bond-quantity"
                name="quantity"
                type="number"
                inputMode="decimal"
                min="0.01"
                step="0.01"
                required={!sellAll}
                value={
                  sellAll && available
                    ? String(Number(available.quantity))
                    : quantity
                }
                readOnly={sellAll}
                aria-describedby={
                  sale && available ? "bond-available" : "bond-quantity-help"
                }
                onChange={(event) => {
                  setSellAll(false)
                  setQuantity(event.target.value)
                }}
              />
              {sale && available ? (
                <div
                  id="bond-available"
                  className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground"
                >
                  <span>
                    {Number(available.quantity) > 0
                      ? `Disponível: ${bondQuantity.format(Number(available.quantity))} títulos${available.value != null ? ` (${investmentMoney(available.value, "BRL")})` : ""}`
                      : "Nenhum título disponível nesta data."}
                  </span>
                  {Number(available.quantity) > 0 ? (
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
              ) : (
                <p
                  id="bond-quantity-help"
                  className="text-sm text-muted-foreground"
                >
                  Como no extrato: o Tesouro vende a partir de 0,01 título.
                </p>
              )}
            </div>
            {sale ? (
              <>
                <div className="grid gap-2">
                  <Label htmlFor="bond-custody">Taxa de custódia</Label>
                  <FieldInput
                    form={form}
                    id="bond-custody"
                    name="fees"
                    type="number"
                    inputMode="decimal"
                    min="0"
                    step="0.01"
                    value={custody}
                    aria-describedby="bond-custody-help"
                    onChange={(event) => {
                      setCustodyEdited(true)
                      setCustody(event.target.value)
                    }}
                  />
                  <p
                    id="bond-custody-help"
                    className="text-sm text-muted-foreground"
                  >
                    {custodyEdited
                      ? "Como no extrato da plataforma."
                      : "A da B3, estimada pelo Cotinga."}
                  </p>
                </div>
                <div className="grid gap-2">
                  <Label htmlFor="bond-withholding">IR retido</Label>
                  <FieldInput
                    form={form}
                    id="bond-withholding"
                    name="withholding_tax"
                    type="number"
                    inputMode="decimal"
                    min="0"
                    step="0.01"
                    value={withholding}
                    aria-describedby="bond-withholding-help"
                    onChange={(event) => {
                      setTaxEdited(true)
                      setWithholding(event.target.value)
                    }}
                  />
                  <p
                    id="bond-withholding-help"
                    className="text-sm text-muted-foreground"
                  >
                    {taxHelp(taxEdited)}
                  </p>
                </div>
                <div className="grid gap-2">
                  <Label htmlFor="bond-iof">IOF</Label>
                  <FieldInput
                    form={form}
                    id="bond-iof"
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
              </>
            ) : (
              <div className="grid gap-2">
                <Label htmlFor="bond-costs">Custos</Label>
                <FieldInput
                  form={form}
                  id="bond-costs"
                  name="fees"
                  type="number"
                  inputMode="decimal"
                  min="0"
                  step="0.01"
                  value={costs}
                  onChange={(event) => setCosts(event.target.value)}
                />
              </div>
            )}
            {fixed ? null : <PlaceFields idPrefix="bond" form={form} />}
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
                {sale ? "Valor líquido" : "Desembolso total"}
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
            action={`Registrar ${labels[type].toLocaleLowerCase("pt-BR")}`}
            onCancel={onCancel}
          />
        </fieldset>
      </form>
      <PlaceDialog form={form} />
    </div>
  )
}
