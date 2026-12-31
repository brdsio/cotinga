"use client"

import { MoneyText } from "@/components/shared/figure"
import { FormEvent, useState } from "react"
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
  BankIssuerPicker,
  type PickedIssuer,
} from "@/components/bank-securities/issuer-picker"
import {
  HoldingChoice,
  MovementFormError,
  MovementFormFooter,
  PlaceDialog,
  PlaceFields,
} from "@/components/shared/movement-form-fields"
import { useDebouncedLookup } from "@/hooks/use-debounced-lookup"
import { useDateCleared, useMovementForm } from "@/hooks/use-movement-form"
import { historyDate } from "@/lib/investments/history"
import {
  isPlace,
  placesOf,
  settleChoice,
  type Place,
} from "@/lib/investments/movement-place"
import type {
  BankIndexer,
  BankMovement,
  BankProduct,
  BankTitle,
  PortfolioOverview,
  BankAvailable,
  BankIssuer,
} from "@/lib/api"
import { api, apiResult } from "@/lib/client"
import { FieldError, FieldInput } from "@/components/shared/field-input"
import type { RegisterLink } from "@/lib/investments/register-link"
import { usePrefilledPick } from "@/hooks/use-prefilled-pick"

type Kind = "application" | "redemption"
/** Where a title is held: a redemption comes from one of them. */
export type BankHolding = Place

const shiftDay = (value: string, offset: number) => {
  const day = new Date(`${value}T12:00:00`)
  day.setDate(day.getDate() + offset)
  return day.toLocaleDateString("en-CA")
}

export const PRODUCTS: { value: BankProduct; label: string }[] = [
  { value: "CDB", label: "CDB" },
  { value: "RDB", label: "RDB" },
  { value: "LCI", label: "LCI" },
  { value: "LCA", label: "LCA" },
  { value: "LCD", label: "LCD" },
  { value: "LC", label: "LC (letra de câmbio)" },
]
const INDEXERS: { value: BankIndexer; label: string; rate: string }[] = [
  { value: "cdi", label: "Pós-fixado (% do CDI)", rate: "% do CDI" },
  {
    value: "cdi_spread",
    label: "CDI + taxa",
    rate: "Taxa sobre o CDI (% a.a.)",
  },
  { value: "prefixado", label: "Prefixado", rate: "Taxa (% a.a.)" },
  { value: "ipca", label: "IPCA + taxa", rate: "Taxa real (% a.a.)" },
]

/** A dialog with the form opens on the first field that can change. */
export function focusBank() {
  return (
    document.getElementById("bank-product") ??
    document.getElementById("bank-title") ??
    document.getElementById("bank-date")
  )
}

export function BankMovementForm({
  initialOverview,
  initialPortfolioId,
  initialAccountId,
  initialTitle,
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
  /** The title of the detail page: its terms are fixed. */
  initialTitle?: BankTitle
  /** On the detail page: where the title is held. */
  holdings?: BankHolding[]
  movement?: BankMovement
  /** An address's fields (`/investments?register=bank-securities&...`):
   * the form opens filled, the issuer (or the title held) picked, and still
   * waits for its button. */
  prefill?: RegisterLink
  onComplete?: (saved: BankMovement) => void | Promise<void>
  onCancel?: () => void
  onPendingChange?: (pending: boolean) => void
}) {
  const { investmentMoney } = useMoney()
  const form = useMovementForm<BankMovement>({
    initialOverview,
    initialPortfolioId,
    initialAccountId,
    movementPlace: movement,
    editing: movement,
    onComplete,
    onPendingChange,
  })
  const { portfolioId, accountId } = form
  const [type, setType] = useState<Kind>(
    movement
      ? movement.movement_type !== "application"
        ? "redemption"
        : "application"
      : prefill?.operation === "sell"
        ? "redemption"
        : "application"
  )
  const [whole, setWhole] = useState(
    movement?.movement_type === "full_redemption"
  )
  // The terms of a new title (an application from the menu).
  const [product, setProduct] = useState<BankProduct>(
    initialTitle?.product ?? prefill?.bankProduct ?? "CDB"
  )
  const [issuer, setIssuer] = useState<PickedIssuer | null>(
    initialTitle
      ? { cnpj: initialTitle.issuer_cnpj, name: initialTitle.issuer_name }
      : null
  )
  const [indexer, setIndexer] = useState<BankIndexer>(
    initialTitle?.indexer ?? prefill?.indexer ?? "cdi"
  )
  // A title by unit has no rate of its own: each purchase brings one.
  const [rate, setRate] = useState(
    movement?.rate ??
      (initialTitle && !initialTitle.by_unit
        ? initialTitle.rate
        : (prefill?.rate ?? ""))
  )
  const [maturity, setMaturity] = useState(
    initialTitle?.maturity ?? prefill?.maturity ?? ""
  )
  const [daily, setDaily] = useState(
    initialTitle?.daily_liquidity ?? prefill?.daily ?? false
  )
  // Bought in the secondary market: each operation a quantity at a unit
  // price (PU), and the rate the purchase's.
  // An address with a quantity and a PU is a purchase in that market.
  const [secondary, setSecondary] = useState(
    !movement &&
      !initialTitle &&
      prefill?.operation !== "sell" &&
      !!prefill?.quantity &&
      !!prefill?.price
  )
  const [quantity, setQuantity] = useState(
    movement?.quantity ?? prefill?.quantity ?? ""
  )
  const [unitPrice, setUnitPrice] = useState(
    movement?.unit_price ?? prefill?.price ?? ""
  )
  // A redemption from the menu picks among the titles held.
  const [titles, setTitles] = useState<BankTitle[] | null>(null)
  const [title, setTitle] = useState<BankTitle | null>(initialTitle ?? null)
  const lastDay = initialTitle ? shiftDay(initialTitle.maturity, -1) : undefined
  const [day, setDay] = useState(() => {
    const date = movement?.movement_date ?? prefill?.date ?? lastWeekday()
    return lastDay && date > lastDay ? "" : date
  })
  const [amount, setAmount] = useState(
    movement?.amount ?? prefill?.amount ?? ""
  )
  const [available, setAvailable] = useState<{
    value: string
    cost: string
    quantity?: string | null
    unitValue?: string | null
  } | null>(null)
  const [withholding, setWithholding] = useState(
    movement && Number(movement.withholding_tax) ? movement.withholding_tax : ""
  )
  const [iof, setIof] = useState(
    movement && Number(movement.iof) ? movement.iof : ""
  )
  const [taxEdited, setTaxEdited] = useState(!!movement)
  const [iofEdited, setIofEdited] = useState(!!movement)
  const [issuerError, setIssuerError] = useState<string | null>(null)
  const redemption = type === "redemption"
  const termsLocked = !!initialTitle || !!movement
  // A title from the secondary market is operated by quantity and PU; a
  // full redemption stays the amount the bank (or the FGC) paid.
  const priced = redemption || termsLocked ? !!title?.by_unit : secondary
  const byPrice = priced && !(redemption && whole)
  const heldOnly = redemption && !initialTitle && !movement
  const fixed = heldOnly
    ? placesOf(title?.holdings)
    : redemption && !movement && holdings?.length
      ? holdings
      : null
  const chosenHolding = fixed?.find((item) =>
    isPlace(item, portfolioId, accountId)
  )

  function settle(choices: BankHolding[]) {
    form.setPlace(
      settleChoice(choices, (item) => isPlace(item, portfolioId, accountId))
    )
  }

  function chooseTitle(next: BankTitle) {
    setTitle(next)
    setAvailable(null)
    setWhole(false)
    settle(placesOf(next.holdings))
  }

  // What the address names, picked as the investor would pick it: the
  // issuer of a new title, or the title held for a redemption.
  usePrefilledPick<BankTitle | BankIssuer>(
    initialTitle || movement ? undefined : prefill?.asset,
    {
      search: async (signal) => {
        if (redemption)
          return (
            await api<{ items: BankTitle[] }>("/api/bank-securities", {
              signal,
            })
          ).items
        const result = await api<{ ready?: boolean; items: BankIssuer[] }>(
          `/api/bank-securities/issuers/search?q=${encodeURIComponent(prefill?.asset ?? "")}`,
          { signal }
        )
        return result.ready !== false ? result.items : null
      },
      codes: (item) => ("instrument_id" in item ? [item.code] : [item.cnpj]),
      names: (item) =>
        "instrument_id" in item
          ? [item.name]
          : [item.name, item.group_name, item.financial_conglomerate],
      pick: (item) => {
        if ("instrument_id" in item) chooseTitle(item)
        else {
          setIssuer(item)
          setIssuerError(null)
        }
      },
      missed: (message) =>
        redemption ? form.setError(message) : setIssuerError(message),
    }
  )

  // The titles held, for a redemption from the menu.
  useDebouncedLookup(heldOnly && !titles ? "titles" : null, {
    delay: 0,
    fetch: (signal) =>
      api<{ items: BankTitle[] }>("/api/bank-securities", { signal }),
    apply: (body) => setTitles(body.items),
    failed: () => setTitles([]),
  })

  // A date left incomplete takes away the previous day's value, after the
  // same pause the date's own error waits for; a typed date keeps it until
  // the new one arrives, so the form does not jump.
  useDateCleared(day, () => setAvailable(null))

  // The value on the curve that day, and what a redemption withholds. Until
  // it arrives, its line says it is on its way, so the dialog does not grow;
  // when it cannot come, it goes.
  const availableAsked =
    redemption && !!title && !!day && !!portfolioId && !!accountId
  const availableKey = [title?.instrument_id, day, portfolioId, accountId].join(
    "|"
  )
  const [availableFailed, setAvailableFailed] = useState<string | null>(null)
  const availableComing =
    availableAsked && !available && availableFailed !== availableKey
  const availableQuery = (() => {
    if (!redemption || !title || !day || !portfolioId || !accountId) return null
    const query = new URLSearchParams({
      instrument_id: String(title.instrument_id),
      date: day,
      portfolio_id: portfolioId,
      investment_account_id: accountId,
    })
    if (movement) query.set("movement_id", String(movement.id))
    if (byPrice) {
      if (Number(quantity) > 0 && Number(unitPrice) > 0) {
        query.set("quantity", quantity)
        query.set("unit_price", unitPrice)
      }
    } else if (Number(amount) > 0) query.set("amount", amount)
    if (whole) query.set("whole", "true")
    return query
  })()
  useDebouncedLookup(availableQuery?.toString() ?? null, {
    fetch: (signal) =>
      apiResult<BankAvailable>("/api/bank-securities/available", {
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
      setAvailable({
        value: body.value,
        cost: body.cost,
        quantity: body.quantity,
        unitValue: body.unit_value,
      })
      setAvailableFailed(null)
      if (!taxEdited) setWithholding(body.tax ?? "")
      if (!iofEdited) setIof(body.iof ?? "")
    },
    // Optional: the investor can type the taxes.
    failed: () => setAvailableFailed(availableKey),
  })

  const gross = byPrice
    ? Number(quantity) > 0 && Number(unitPrice) > 0
      ? Math.round(Number(quantity) * Number(unitPrice) * 100) / 100
      : null
    : Number(amount) > 0
      ? Number(amount)
      : null
  const net =
    gross == null
      ? null
      : redemption
        ? gross - (Number(withholding) || 0) - (Number(iof) || 0)
        : gross
  const rateLabel =
    INDEXERS.find((item) => item.value === indexer)?.rate ?? "Taxa"

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (form.pending) return
    const wrongRate =
      !redemption &&
      (rate === "" || !(Number(rate) >= 0)) &&
      (byPrice ? "Informe a taxa da compra." : "Informe a taxa.")
    const ready = form.check(event, {
      "bank-issuer":
        !redemption &&
        !initialTitle &&
        !issuer &&
        "Escolha o emissor pela busca.",
      "bank-title": redemption && !title && "Escolha o título a resgatar.",
      "bank-holding":
        title && fixed && !chosenHolding && "Escolha a plataforma.",
      "bank-rate": !termsLocked && wrongRate,
      "bank-purchase-rate": termsLocked && byPrice && wrongRate,
      "bank-quantity":
        byPrice && !(Number(quantity) > 0) && "Informe a quantidade.",
      "bank-unit-price":
        byPrice && !(Number(unitPrice) > 0) && "Informe o preço unitário.",
      "bank-amount":
        !byPrice &&
        !(Number(amount) > 0) &&
        (redemption
          ? "Informe o valor bruto resgatado."
          : "Informe o valor aplicado."),
    })
    if (!ready) return
    const terms =
      !redemption && !initialTitle && issuer
        ? {
            product,
            issuer_cnpj: issuer.cnpj,
            indexer,
            rate: String(Number(rate)),
            maturity,
            daily_liquidity: daily,
            by_unit: secondary,
          }
        : null
    await form.save({
      path: "/api/bank-securities/movements",
      body: {
        portfolio_id: Number(portfolioId),
        investment_account_id: Number(accountId),
        movement_type: redemption
          ? whole
            ? "full_redemption"
            : "redemption"
          : "application",
        instrument_id: terms ? null : (title?.instrument_id ?? null),
        terms,
        movement_date: day,
        ...(byPrice
          ? {
              amount: null,
              quantity: String(Number(quantity)),
              unit_price: String(Number(unitPrice)),
              // Each purchase of a title by unit has its own rate.
              rate: !redemption ? String(Number(rate)) : null,
            }
          : { amount: Number(amount).toFixed(2) }),
        withholding_tax: redemption
          ? (Number(withholding) || 0).toFixed(2)
          : "0",
        iof: redemption ? (Number(iof) || 0).toFixed(2) : "0",
      },
      invalid:
        "Confira os campos: data, valor, taxa e vencimento devem ser válidos.",
      failed: "Não foi possível salvar a operação.",
      // Marked to the curve: no market data to follow.
      marketData: false,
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
            : "Registrar operação em renda fixa bancária"}
        </DialogTitle>
        <DialogDescription>
          {movement
            ? "Corrija os dados desta operação. A posição será recalculada."
            : "CDB, RDB, LCI, LCA, LCD e LC, marcados na curva. O vencimento entra sozinho."}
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
              setAvailable(null)
              setWhole(false)
              if (next === "redemption" && !initialTitle && !movement) {
                setTitle(null)
                form.setPlace(null)
              } else if (
                next === "redemption" &&
                !movement &&
                holdings?.length
              ) {
                settle(holdings)
              } else if (next === "application" && fixed) {
                form.resetPlace()
              }
            }}
          >
            <TabsList aria-label="Tipo de operação">
              <TabsTrigger value="application" disabled={!!movement}>
                Aplicação
              </TabsTrigger>
              <TabsTrigger value="redemption" disabled={!!movement}>
                Resgate
              </TabsTrigger>
            </TabsList>
          </Tabs>
          <div className="grid items-start gap-x-4 gap-y-6 sm:grid-cols-2">
            {redemption ? (
              initialTitle || movement ? (
                <div className="grid gap-2 sm:col-span-2">
                  <span className="text-sm leading-none font-medium">
                    Título
                  </span>
                  <p className="truncate">
                    {title?.name ?? initialTitle?.name}
                  </p>
                </div>
              ) : (
                <div className="grid gap-2 sm:col-span-2">
                  <Label htmlFor="bank-title">Título</Label>
                  <Select
                    name="instrument_id"
                    value={title ? String(title.instrument_id) : null}
                    items={(titles ?? []).map((item) => ({
                      value: String(item.instrument_id),
                      label: item.name,
                    }))}
                    onValueChange={(value) => {
                      const next = titles?.find(
                        (item) => String(item.instrument_id) === value
                      )
                      if (next) chooseTitle(next)
                    }}
                    disabled={!titles?.length}
                  >
                    <SelectTrigger
                      id="bank-title"
                      aria-required="true"
                      {...form.invalid("bank-title", !title)}
                      className="w-full"
                    >
                      <SelectValue
                        placeholder={
                          titles == null
                            ? "Carregando…"
                            : titles.length === 0
                              ? "Nenhum título em carteira"
                              : "Escolha um título em carteira"
                        }
                      />
                    </SelectTrigger>
                    <SelectContent>
                      {(titles ?? []).map((item) => (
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
                    id="bank-title"
                    message={form.problem("bank-title", !title)}
                  />
                </div>
              )
            ) : termsLocked ? (
              <div className="grid gap-2 sm:col-span-2">
                <span className="text-sm leading-none font-medium">Título</span>
                <p className="grid min-w-0">
                  <span className="truncate">{title?.name}</span>
                  <span className="truncate text-sm text-muted-foreground">
                    {title
                      ? `${title.issuer_name} · vence em ${historyDate(title.maturity)}${title.daily_liquidity ? " · liquidez diária" : ""}`
                      : null}
                  </span>
                </p>
              </div>
            ) : (
              <>
                <div className="grid gap-2">
                  <Label htmlFor="bank-product">Produto</Label>
                  <Select
                    name="product"
                    value={product}
                    items={PRODUCTS}
                    onValueChange={(value) => setProduct(value as BankProduct)}
                  >
                    <SelectTrigger id="bank-product" className="w-full">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {PRODUCTS.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="grid gap-2">
                  <Label htmlFor="bank-indexer">Rentabilidade</Label>
                  <Select
                    name="indexer"
                    value={indexer}
                    items={INDEXERS}
                    onValueChange={(value) => setIndexer(value as BankIndexer)}
                  >
                    <SelectTrigger id="bank-indexer" className="w-full">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {INDEXERS.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <BankIssuerPicker
                  id="bank-issuer"
                  value={issuer}
                  onChange={(next) => {
                    setIssuer(next)
                    setIssuerError(null)
                  }}
                  error={issuerError ?? form.problem("bank-issuer", !issuer)}
                />
                <div className="grid gap-2">
                  <Label htmlFor="bank-rate">{rateLabel}</Label>
                  <FieldInput
                    form={form}
                    id="bank-rate"
                    name="rate"
                    type="number"
                    inputMode="decimal"
                    min="0"
                    step="any"
                    required
                    value={rate}
                    aria-describedby="bank-rate-help"
                    onChange={(event) => setRate(event.target.value)}
                  />
                  <p
                    id="bank-rate-help"
                    className="text-sm text-muted-foreground"
                  >
                    {indexer === "ipca"
                      ? "Corrigido pelo IPCA como a NTN-B: o índice muda no dia 15."
                      : indexer === "cdi"
                        ? "Como no extrato: 100 para 100% do CDI."
                        : "Ao ano, em dias úteis (base 252)."}
                  </p>
                </div>
                <div className="grid gap-2">
                  <Label htmlFor="bank-maturity">Vencimento</Label>
                  <TradeDatePicker
                    id="bank-maturity"
                    problem={form.problem("bank-maturity")}
                    name="maturity"
                    calendar="any"
                    future
                    min={day ? shiftDay(day, 1) : undefined}
                    minReason="O vencimento tem de ser depois da data da aplicação."
                    value={maturity}
                    onChange={setMaturity}
                  />
                </div>
                <div className="flex items-center gap-2 sm:col-span-2">
                  <input
                    id="bank-daily"
                    name="daily_liquidity"
                    type="checkbox"
                    className="size-4 accent-primary"
                    checked={daily}
                    onChange={(event) => setDaily(event.target.checked)}
                  />
                  <Label htmlFor="bank-daily">Liquidez diária</Label>
                </div>
                <div className="grid gap-1 sm:col-span-2">
                  <div className="flex items-center gap-2">
                    <input
                      id="bank-secondary"
                      name="by_unit"
                      type="checkbox"
                      className="size-4 accent-primary"
                      checked={secondary}
                      aria-describedby="bank-secondary-help"
                      onChange={(event) => setSecondary(event.target.checked)}
                    />
                    <Label htmlFor="bank-secondary">
                      Comprado no mercado secundário
                    </Label>
                  </div>
                  <p
                    id="bank-secondary-help"
                    className="text-sm text-muted-foreground"
                  >
                    {secondary
                      ? "A taxa acima é a da sua compra, como na nota. Cada compra rende nessa taxa a partir do PU pago, com o ágio ou deságio embutido."
                      : "Com ágio ou deságio: informe a quantidade, o PU e a taxa de compra."}
                  </p>
                </div>
              </>
            )}
            {fixed ? (
              <HoldingChoice
                id="bank-holding"
                form={form}
                choices={fixed}
                chosen={chosenHolding}
                onChoose={(next) => {
                  form.setPlace(next)
                  setAvailable(null)
                }}
              />
            ) : null}
            <div className="grid gap-2">
              <Label htmlFor="bank-date">
                {redemption ? "Data do resgate" : "Data da aplicação"}
              </Label>
              <TradeDatePicker
                id="bank-date"
                problem={form.problem("bank-date")}
                name="movement_date"
                calendar="ANBIMA"
                max={lastDay}
                maxReason="A operação deve ser anterior ao vencimento do título."
                value={day}
                onChange={(value) => {
                  setDay(value)
                }}
              />
            </div>
            {byPrice ? (
              <>
                <div className="grid gap-2">
                  <Label htmlFor="bank-unit-price">
                    {redemption ? "PU de venda" : "PU de compra"}
                  </Label>
                  <FieldInput
                    form={form}
                    id="bank-unit-price"
                    name="unit_price"
                    type="number"
                    inputMode="decimal"
                    min="0"
                    step="any"
                    required
                    value={unitPrice}
                    aria-describedby="bank-unit-price-help"
                    onChange={(event) => setUnitPrice(event.target.value)}
                  />
                  <p
                    id="bank-unit-price-help"
                    className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground"
                  >
                    <span>
                      {redemption && available?.unitValue
                        ? `PU na curva da compra: ${investmentMoney(available.unitValue, "BRL")}.`
                        : "Preço unitário da nota, com ágio ou deságio."}
                    </span>
                    {redemption ? (
                      <Button
                        type="button"
                        variant="link"
                        size="sm"
                        className="h-auto p-0"
                        onClick={() => setWhole(true)}
                      >
                        Resgate total pelo valor pago
                      </Button>
                    ) : null}
                  </p>
                </div>
                <div className="grid gap-2">
                  <Label htmlFor="bank-quantity">
                    {redemption ? "Quantidade vendida" : "Quantidade comprada"}
                  </Label>
                  <FieldInput
                    form={form}
                    id="bank-quantity"
                    name="quantity"
                    type="number"
                    inputMode="decimal"
                    min="0"
                    step="any"
                    required
                    value={quantity}
                    aria-describedby={
                      redemption && (available || availableComing)
                        ? "bank-available"
                        : undefined
                    }
                    onChange={(event) => setQuantity(event.target.value)}
                  />
                  {redemption && available ? (
                    <div
                      id="bank-available"
                      className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground"
                    >
                      <span>
                        {Number(available.quantity) > 0
                          ? `${Number(available.quantity).toLocaleString("pt-BR")} na plataforma · na curva: ${investmentMoney(available.value, "BRL")}`
                          : "Nada aplicado nesta plataforma nesta data."}
                      </span>
                      {Number(available.quantity) > 0 ? (
                        <Button
                          type="button"
                          variant="link"
                          size="sm"
                          className="h-auto p-0"
                          onClick={() => setQuantity(available.quantity ?? "")}
                        >
                          Vender tudo
                        </Button>
                      ) : null}
                    </div>
                  ) : availableComing ? (
                    <p
                      id="bank-available"
                      className="text-sm text-muted-foreground"
                    >
                      Buscando a posição…
                    </p>
                  ) : null}
                </div>
                {!redemption && termsLocked ? (
                  <div className="grid gap-2">
                    <Label htmlFor="bank-purchase-rate">Taxa da compra</Label>
                    <FieldInput
                      form={form}
                      id="bank-purchase-rate"
                      name="rate"
                      type="number"
                      inputMode="decimal"
                      min="0"
                      step="any"
                      required
                      value={rate}
                      aria-describedby="bank-purchase-rate-help"
                      onChange={(event) => setRate(event.target.value)}
                    />
                    <p
                      id="bank-purchase-rate-help"
                      className="text-sm text-muted-foreground"
                    >
                      {`${rateLabel}, como na nota. Cada compra rende na própria taxa.`}
                    </p>
                  </div>
                ) : null}
              </>
            ) : (
              <div className="grid gap-2">
                <Label htmlFor="bank-amount">
                  {redemption
                    ? priced
                      ? "Valor bruto pago pelo banco ou FGC"
                      : "Valor bruto resgatado"
                    : "Valor aplicado"}
                </Label>
                <FieldInput
                  form={form}
                  id="bank-amount"
                  name="amount"
                  type="number"
                  inputMode="decimal"
                  min="0.01"
                  step="0.01"
                  required
                  value={amount}
                  aria-describedby={
                    !redemption
                      ? "bank-amount-help"
                      : available || availableComing
                        ? `bank-available${whole ? " bank-whole-help" : ""}`
                        : undefined
                  }
                  onChange={(event) => setAmount(event.target.value)}
                />
                {redemption && available ? (
                  <div
                    id="bank-available"
                    className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground"
                  >
                    <span>
                      {Number(available.value) > 0
                        ? `Na curva: ${investmentMoney(available.value, "BRL")}`
                        : "Nada aplicado nesta plataforma nesta data."}
                    </span>
                    {Number(available.value) > 0 ? (
                      <Button
                        type="button"
                        variant="link"
                        size="sm"
                        className="h-auto p-0"
                        aria-pressed={whole}
                        onClick={() => {
                          if (!whole) setAmount(available.value)
                          setWhole(!whole)
                        }}
                      >
                        {whole
                          ? priced
                            ? "Vender por quantidade e PU"
                            : "Resgate parcial"
                          : "Resgatar tudo"}
                      </Button>
                    ) : null}
                  </div>
                ) : availableComing ? (
                  <p
                    id="bank-available"
                    className="text-sm text-muted-foreground"
                  >
                    Buscando o valor na curva…
                  </p>
                ) : redemption ? null : (
                  <p
                    id="bank-amount-help"
                    className="text-sm text-muted-foreground"
                  >
                    Cada aplicação rende desde a própria data.
                  </p>
                )}
                {redemption && whole ? (
                  <p
                    id="bank-whole-help"
                    className="text-sm text-muted-foreground"
                  >
                    Resgate total: o título fecha pelo valor que o banco pagou,
                    mesmo diferente da curva.
                  </p>
                ) : null}
              </div>
            )}
            {redemption ? (
              <>
                <div className="grid gap-2">
                  <Label htmlFor="bank-withholding">IR retido</Label>
                  <FieldInput
                    form={form}
                    id="bank-withholding"
                    name="withholding_tax"
                    type="number"
                    inputMode="decimal"
                    min="0"
                    step="0.01"
                    value={withholding}
                    aria-describedby="bank-withholding-help"
                    onChange={(event) => {
                      setTaxEdited(true)
                      setWithholding(event.target.value)
                    }}
                  />
                  <p
                    id="bank-withholding-help"
                    className="text-sm text-muted-foreground"
                  >
                    {taxHelp(taxEdited)}
                  </p>
                </div>
                <div className="grid gap-2">
                  <Label htmlFor="bank-iof">IOF</Label>
                  <FieldInput
                    form={form}
                    id="bank-iof"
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
            ) : null}
            {fixed ? null : <PlaceFields idPrefix="bank" form={form} />}
          </div>
          <dl className="grid grid-cols-2 gap-x-4 border-t pt-4">
            <div>
              <dt className="text-sm text-muted-foreground">
                {redemption ? "Valor bruto" : "Valor aplicado"}
              </dt>
              <dd className="mt-1 text-lg font-medium tabular-nums">
                <MoneyText
                  text={gross != null ? investmentMoney(gross, "BRL") : "—"}
                />
              </dd>
            </div>
            {redemption ? (
              <div>
                <dt className="text-sm text-muted-foreground">Valor líquido</dt>
                <dd className="mt-1 text-lg font-medium tabular-nums">
                  <MoneyText
                    text={net != null ? investmentMoney(net, "BRL") : "—"}
                  />
                </dd>
              </div>
            ) : null}
          </dl>
          <MovementFormError form={form} />
          <MovementFormFooter
            form={form}
            editing={!!movement}
            action={redemption ? "Registrar resgate" : "Registrar aplicação"}
            onCancel={onCancel}
          />
        </fieldset>
      </form>
      <PlaceDialog form={form} />
    </div>
  )
}
