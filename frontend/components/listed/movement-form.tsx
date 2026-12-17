"use client"

import { MoneyText } from "@/components/shared/figure"
import { FormEvent, RefObject, useEffect, useRef, useState } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import { useRouter } from "next/navigation"
import { Plus } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
  ComboboxTrigger,
  ComboboxValue,
} from "@/components/ui/combobox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  lastWeekday,
  TradeDatePicker,
} from "@/components/shared/trade-date-picker"
import {
  MovementFormError,
  PlaceDialog,
} from "@/components/shared/movement-form-fields"
import { FieldError, FieldInput } from "@/components/shared/field-input"
import { errorProps } from "@/lib/shared/field-errors"
import { useDebouncedLookup } from "@/hooks/use-debounced-lookup"
import { useDateCleared, useMovementForm } from "@/hooks/use-movement-form"
import { historyDate } from "@/lib/investments/history"
import { apiErrorMessage } from "@/lib/api-error"
import { quantityFormat } from "@/lib/investments/format"
import { accountLabel } from "@/lib/investments/movement-place"
import type { RegisterLink } from "@/lib/investments/register-link"
import type {
  PortfolioOverview,
  Trade,
  InstrumentQuote,
  ShortSaleRefusal,
} from "@/lib/api"
import { apiResult } from "@/lib/client"

type Option = { value: string; label: string; detail?: string }
const TICKER = /^[A-Z0-9]{4,12}$/
const FETCHING_PRICE = "Buscando o preço na B3…"

function normalized(value: string) {
  return value.normalize("NFD").replace(/[̀-ͯ]/g, "").toLocaleLowerCase("pt-BR")
}

export function SearchSelect({
  id,
  name: fieldName,
  label,
  options,
  value,
  onChange,
  onAdd,
  buttonRef,
  error,
}: {
  id: string
  name: string
  label: string
  options: Option[]
  value: string
  onChange: (value: string) => void
  onAdd: (query: string) => void
  buttonRef: RefObject<HTMLButtonElement | null>
  /** What is wrong with the choice, said under it. */
  error?: string
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const selected = options.find((item) => item.value === value) ?? null
  const name = label.toLocaleLowerCase("pt-BR")
  return (
    <div className="grid gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Combobox
        name={fieldName}
        items={options}
        value={selected}
        onValueChange={(item: Option | null) => {
          if (item) onChange(item.value)
        }}
        itemToStringLabel={(item: Option) => item.label}
        isItemEqualToValue={(item: Option, current: Option) =>
          item.value === current.value
        }
        filter={(item: Option, search: string) =>
          normalized(item.label).includes(normalized(search))
        }
        inputValue={query}
        onInputValueChange={setQuery}
        open={open}
        onOpenChange={setOpen}
      >
        <ComboboxTrigger
          render={
            <Button
              ref={buttonRef}
              id={id}
              type="button"
              variant="outline"
              aria-required="true"
              {...errorProps(!!error, `${id}-problem`)}
              className="w-full justify-between font-normal"
            />
          }
        >
          <ComboboxValue>
            {(item: Option | null) =>
              item ? (
                <span className="min-w-0 truncate">{item.label}</span>
              ) : (
                <span className="text-muted-foreground">Selecione {name}</span>
              )
            }
          </ComboboxValue>
        </ComboboxTrigger>
        <ComboboxContent className="min-w-(--anchor-width)">
          <ComboboxInput
            showTrigger={false}
            aria-label={`Buscar ${name}`}
            placeholder={`Buscar ${name}`}
          />
          <ComboboxEmpty>Nenhum resultado para a busca.</ComboboxEmpty>
          <ComboboxList>
            {(item: Option) => (
              <ComboboxItem key={item.value} value={item}>
                <span className="min-w-0 flex-1 truncate">{item.label}</span>
                {item.detail ? (
                  <span className="text-muted-foreground">{item.detail}</span>
                ) : null}
              </ComboboxItem>
            )}
          </ComboboxList>
          <div className="border-t p-1">
            <Button
              type="button"
              variant="ghost"
              className="w-full justify-start font-normal"
              onClick={() => {
                const suggestion = query.trim()
                setOpen(false)
                onAdd(suggestion)
              }}
            >
              <Plus />
              Adicionar {name}
            </Button>
          </div>
        </ComboboxContent>
      </Combobox>
      <FieldError id={id} message={error} />
    </div>
  )
}

export function CreateNameDialog({
  open,
  kind,
  suggestion,
  pending,
  error,
  onClose,
  onSave,
}: {
  open: boolean
  kind: "portfolio" | "account"
  suggestion: string
  pending: boolean
  error: string | null
  onClose: () => void
  onSave: (name: string) => void
}) {
  const [name, setName] = useState(suggestion)
  const inputRef = useRef<HTMLInputElement>(null)
  // A refused name is the one to correct.
  useEffect(() => {
    if (error) inputRef.current?.focus()
  }, [error])
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent initialFocus={inputRef}>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (name.trim()) onSave(name.trim())
          }}
        >
          <DialogHeader>
            <DialogTitle>
              {kind === "portfolio" ? "Novo portfólio" : "Adicionar plataforma"}
            </DialogTitle>
            <DialogDescription>
              {kind === "portfolio"
                ? "Escolha um nome para organizar seus investimentos."
                : "Informe o nome da plataforma."}
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor={`${kind}-name`}>
              {kind === "portfolio"
                ? "Nome do portfólio"
                : "Nome da plataforma"}
            </Label>
            <Input
              ref={inputRef}
              id={`${kind}-name`}
              name="name"
              aria-invalid={!!error}
              aria-describedby={error ? `${kind}-name-error` : undefined}
              value={name}
              minLength={kind === "portfolio" ? 1 : 2}
              maxLength={kind === "portfolio" ? 120 : 160}
              required
              onChange={(event) => setName(event.target.value)}
            />
          </div>
          {error ? (
            <p
              id={`${kind}-name-error`}
              role="alert"
              className="text-sm text-destructive"
            >
              {error}
            </p>
          ) : null}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={onClose}
            >
              Cancelar
            </Button>
            <Button type="submit" disabled={pending || !name.trim()}>
              {kind === "portfolio"
                ? pending
                  ? "Criando…"
                  : "Criar"
                : pending
                  ? "Salvando…"
                  : "Adicionar"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The arrow keys move a price by a cent, from the cent it is in:
 * 89,6500239234 goes up to 89,66 and down to 89,65. */
function stepCents(value: string, up: boolean) {
  const cents = (Number(value) || 0) * 100
  // A float a hair off the cent (89.65 * 100) still counts as on it.
  const next = up ? Math.floor(cents + 1e-6) + 1 : Math.ceil(cents - 1e-6) - 1
  return (Math.max(next, 1) / 100).toFixed(2)
}

/** A dialog with the form opens on the ticker, not on the Compra/Venda tabs. */
export function focusTicker() {
  return document.getElementById("ticker")
}

export function InvestmentForm({
  initialOverview,
  initialPortfolioId,
  initialAccountId,
  initialTicker,
  trade,
  repeatTrade,
  prefill,
  onComplete,
  onCancel,
  onPendingChange,
}: {
  initialOverview: PortfolioOverview
  initialPortfolioId?: number
  initialAccountId?: number
  initialTicker?: string
  /** An address's fields (`/investments?register=listed&...`): the form
   * opens filled, and still waits for its button. */
  prefill?: RegisterLink
  trade?: Trade
  repeatTrade?: Trade
  onComplete?: (saved: Trade) => void | Promise<void>
  onCancel: () => void
  onPendingChange?: (pending: boolean) => void
}) {
  const { investmentMoney } = useMoney()
  const router = useRouter()
  const initialTrade = trade ?? repeatTrade
  const form = useMovementForm<Trade>({
    initialOverview,
    initialPortfolioId,
    initialAccountId,
    movementPlace: initialTrade,
    editing: trade,
    onComplete,
    onPendingChange,
    afterSave: () => {
      router.push("/investments")
      router.refresh()
    },
  })
  const { portfolios, accounts, portfolioId, accountId } = form
  const linkTicker = prefill?.asset?.toUpperCase()
  const [ticker, setTicker] = useState(
    initialTrade?.ticker ?? initialTicker ?? linkTicker ?? ""
  )
  const [tickerError, setTickerError] = useState<string | null>(null)
  // Repeating records a new operation, so it starts today; editing keeps its date.
  const [tradeDate, setTradeDate] = useState(
    trade?.trade_date ?? prefill?.date ?? lastWeekday()
  )
  // The ticker's error shows once the investor leaves the field (or the date
  // changes it), not at each pause while the code is still being typed.
  const [tickerFocused, setTickerFocused] = useState(false)
  // Codes no longer traded exist only on their own dates: check again
  // whenever the date changes (the date input clears the previous error).
  useDebouncedLookup(
    tradeDate && /^[A-Z0-9]{4,12}$/.test(ticker)
      ? `${ticker}|${tradeDate}`
      : null,
    {
      delay: 400,
      fetch: (signal) =>
        apiResult("/api/instruments/metadata", {
          method: "POST",
          body: { ticker, trade_date: tradeDate },
          signal,
        }),
      apply: (response) => {
        // A code that trades on the new date clears the previous error.
        if (response.ok) setTickerError(null)
        if (response.status === 404)
          // The server explains a code that did not trade on that date.
          setTickerError(
            apiErrorMessage(
              response.body,
              "Ticker não encontrado. Confira o código do instrumento."
            )
          )
      },
      // Identification can be retried on submission.
    }
  )
  const [quantity, setQuantity] = useState(
    initialTrade?.quantity ?? prefill?.quantity ?? ""
  )
  const [operationType, setOperationType] = useState<"buy" | "sell">(
    initialTrade?.operation_type ??
      (prefill?.operation === "sell" ? "sell" : "buy")
  )
  const [unitPrice, setUnitPrice] = useState(
    initialTrade?.unit_price ?? prefill?.price ?? ""
  )
  const openingTicker = initialTicker ?? linkTicker
  // Where the suggested price came from ("Fechamento de 11/11/2022"). The
  // line is there from the start while the price is on its way, so the
  // dialog does not grow when it arrives.
  const [priceHint, setPriceHint] = useState<string | null>(
    !initialTrade &&
      !prefill?.price &&
      openingTicker &&
      TICKER.test(openingTicker)
      ? FETCHING_PRICE
      : null
  )
  // A price the address brings is the investor's: no suggestion over it.
  const priceEdited = useRef(!!initialTrade || !!prefill?.price)
  const quoteRequestVersion = useRef(0)
  // A past trade starts from that session's close, in that day's units (as
  // on the note); today's starts from the latest quote.
  const pastTrade = tradeDate < new Date().toLocaleDateString("en-CA")
  useDebouncedLookup(
    !trade && tradeDate && /^[A-Z0-9]{4,12}$/.test(ticker)
      ? `${ticker}|${tradeDate}`
      : null,
    {
      delay: ticker === openingTicker ? 0 : 300,
      // A price the investor typed stays; a suggestion picked meanwhile bumps
      // the version, and the answer to the older request is dropped.
      fetch: async (signal) => {
        if (priceEdited.current) return null
        const version = quoteRequestVersion.current
        const response = await apiResult<
          Pick<InstrumentQuote, "suggested_unit_price"> & {
            trading_date?: string
          }
        >(
          pastTrade
            ? `/api/instruments/session?ticker=${encodeURIComponent(ticker)}&date=${tradeDate}`
            : `/api/instruments/quote?ticker=${encodeURIComponent(ticker)}`,
          { signal }
        )
        return { version, quote: response.ok ? response.body : null }
      },
      apply: (result) => {
        if (!result || priceEdited.current) return
        if (quoteRequestVersion.current !== result.version) return
        const quote = result.quote
        if (quote?.suggested_unit_price == null) {
          // No price for this day: the previous day's would mislead.
          setUnitPrice("")
          setPriceHint(null)
          return
        }
        setUnitPrice(quote.suggested_unit_price)
        setPriceHint(
          pastTrade && quote.trading_date
            ? `Fechamento de ${historyDate(quote.trading_date)}`
            : "Última cotação da B3"
        )
      },
      // Suggestions are optional; the user can always enter the purchase price.
      failed: () => {
        if (!priceEdited.current)
          setPriceHint((hint) => (hint === FETCHING_PRICE ? null : hint))
      },
    }
  )
  // Empty counts as no costs, like the other fields start empty.
  const [fees, setFees] = useState(initialTrade?.fees ?? prefill?.fees ?? "")
  // B3's year of a past date the address brings: fetched while the form
  // opens, as when the date is typed.
  const linkDate = prefill?.date
  useEffect(() => {
    if (linkDate && linkDate < new Date().toLocaleDateString("en-CA"))
      void apiResult("/api/market-data/prefetch", {
        method: "POST",
        body: { trade_date: linkDate },
      }).catch(() => undefined)
  }, [linkDate])
  // A sale below the holding needs the investor to confirm a short sale.
  const [shortSale, setShortSale] = useState(trade?.short_sale ?? false)
  // The refused sale and what was held then; editing any field it depends on
  // dismisses it, since the sale was probably a mistake being corrected.
  const [shortWarning, setShortWarning] = useState<{
    key: string
    available: string | null
    message: string
  } | null>(null)
  const shownTickerError = tickerFocused ? null : tickerError
  // A date left incomplete takes away the previous day's hint, after the same
  // pause the date's own error waits for.
  useDateCleared(tradeDate, () =>
    setPriceHint((hint) => (priceEdited.current ? hint : null))
  )
  const gross = (Number(quantity) || 0) * (Number(unitPrice) || 0)
  const total = gross + (operationType === "buy" ? 1 : -1) * (Number(fees) || 0)
  const currency =
    accounts.find((account) => String(account.id) === accountId)
      ?.default_currency ?? "BRL"
  const saleKey = [
    operationType,
    ticker,
    tradeDate,
    quantity,
    portfolioId,
    accountId,
  ].join("|")
  const shortPending = shortWarning?.key === saleKey && operationType === "sell"
  function shortMessage() {
    if (!shortWarning) return null
    const held = shortWarning.available
    // An edit can make another, later sale go short; then the server's text
    // explains which one.
    if (trade || held == null) return shortWarning.message
    const date = tradeDate.split("-").reverse().join("/")
    if (Number(held) === 0) {
      const portfolio = portfolios.find(
        (item) => String(item.id) === portfolioId
      )?.name
      const account = accounts.find((item) => String(item.id) === accountId)
      const place = [portfolio, account ? accountLabel(account) : null]
        .filter(Boolean)
        .join(" · ")
      return `Você não tinha ${ticker} em ${place} em ${date}. Se for uma venda a descoberto, a posição ficará vendida até a recompra.`
    }
    const rest = Number(quantity) - Number(held)
    return `Você tinha ${quantityFormat.format(Number(held))} ${ticker} em ${date}. As outras ${quantityFormat.format(rest)} abrem uma posição vendida até a recompra.`
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (form.pending) return
    if (
      !form.check(event, {
        ticker: TICKER.test(ticker)
          ? tickerError
          : "Informe o código da B3, como PETR4.",
      })
    )
      return
    // Submitting again over the notice is the confirmation.
    const short = operationType === "sell" && (shortSale || shortPending)
    setShortWarning(null)
    await form.save({
      path: "/api/listed/movements",
      body: {
        portfolio_id: Number(portfolioId),
        investment_account_id: Number(accountId),
        ticker,
        operation_type: operationType,
        trade_date: tradeDate,
        quantity,
        unit_price: unitPrice,
        fees: fees || "0",
        short_sale: short,
      },
      invalid:
        "Confira os campos: ticker, data, quantidade, preço e custos devem ser válidos.",
      failed: trade
        ? "Não foi possível salvar a operação."
        : "Não foi possível registrar a operação.",
      refused: (result) => {
        const payload = result.body as { detail?: ShortSaleRefusal } | null
        if (payload?.detail?.code !== "short_sale_required") return false
        setShortWarning({
          key: saleKey,
          available: payload.detail.available ?? null,
          message: payload.detail.message,
        })
        return true
      },
      onSaved: () => {
        if (short) setShortSale(true)
      },
    })
  }
  // Totals mean something once there is a quantity and a price.
  const filled = Number(quantity) > 0 && Number(unitPrice) > 0
  const accountField = (
    <SearchSelect
      id="trade-account"
      name="investment_account_id"
      error={form.problem("trade-account", !accountId)}
      label="Plataforma"
      options={accounts.map((item) => ({
        value: String(item.id),
        label: accountLabel(item),
        detail: item.default_currency,
      }))}
      value={accountId}
      onChange={form.setAccountId}
      onAdd={(suggestion) => form.openDialog("account", suggestion)}
      buttonRef={form.accountRef}
    />
  )
  const tickerField = (
    <div className="grid gap-2">
      <Label htmlFor="ticker">Ticker</Label>
      <FieldInput
        form={form}
        id="ticker"
        name="ticker"
        value={ticker}
        maxLength={12}
        minLength={4}
        required
        pattern="[A-Za-z0-9]+"
        className="uppercase"
        aria-describedby={shownTickerError ? "ticker-error" : undefined}
        onFocus={() => setTickerFocused(true)}
        onBlur={() => setTickerFocused(false)}
        onChange={(event) => {
          const value = event.target.value.toUpperCase()
          if (value !== ticker) {
            setTickerError(null)
            quoteRequestVersion.current++
            if (!priceEdited.current && !trade) {
              // Another code: its price is on its way, in the same line.
              setUnitPrice("")
              setPriceHint(TICKER.test(value) ? FETCHING_PRICE : null)
            }
          }
          setTicker(value)
        }}
      />
      {shownTickerError && !form.problem("ticker") ? (
        <p id="ticker-error" className="text-sm text-destructive">
          {tickerError}
        </p>
      ) : null}
    </div>
  )
  const busy = form.pending || form.dialogPending
  return (
    <div className="grid w-full max-w-3xl gap-4">
      <header className="grid gap-1">
        <DialogTitle>
          {trade
            ? "Editar operação"
            : repeatTrade
              ? "Repetir operação"
              : "Registrar operação"}
        </DialogTitle>
        {/* The title says it all, except what an edit does to the position. */}
        {trade ? (
          <DialogDescription>
            Corrija os dados desta operação. A posição será recalculada.
          </DialogDescription>
        ) : null}
      </header>
      <form className="grid gap-6" {...form.formProps} onSubmit={submit}>
        <fieldset disabled={busy} className="grid min-w-0 gap-6">
          <Tabs
            value={operationType}
            onValueChange={(value) => setOperationType(value as "buy" | "sell")}
          >
            <TabsList aria-label="Tipo de operação">
              <TabsTrigger value="buy" disabled={busy}>
                Compra
              </TabsTrigger>
              <TabsTrigger value="sell" disabled={busy}>
                Venda
              </TabsTrigger>
            </TabsList>
          </Tabs>
          {/* The order of every movement form: what, date, price, quantity,
              costs and taxes, then the portfolio and the platform. */}
          <div className="grid items-start gap-x-4 gap-y-6 sm:grid-cols-2">
            {tickerField}
            <div className="grid gap-2">
              <Label htmlFor="trade-date">Data da operação</Label>
              <TradeDatePicker
                id="trade-date"
                problem={form.problem("trade-date")}
                name="trade_date"
                value={tradeDate}
                onChange={(value) => {
                  if (value !== tradeDate) {
                    // The price, its hint and the ticker's error stay until
                    // the new day's arrive, so the form does not jump while
                    // the date is typed.
                    quoteRequestVersion.current++
                    // B3's year of a past date: fetched while the form is filled.
                    if (
                      value &&
                      value < new Date().toLocaleDateString("en-CA")
                    ) {
                      void apiResult("/api/market-data/prefetch", {
                        method: "POST",
                        body: { trade_date: value },
                      }).catch(() => undefined)
                    }
                  }
                  setTradeDate(value)
                }}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="unit-price">Preço unitário</Label>
              <FieldInput
                form={form}
                id="unit-price"
                name="unit_price"
                type="number"
                inputMode="decimal"
                min="0.0000000001"
                // Any precision: an imported note keeps the average of its lines.
                step="any"
                value={unitPrice}
                required
                aria-describedby={priceHint ? "unit-price-hint" : undefined}
                onKeyDown={(event) => {
                  if (event.key !== "ArrowUp" && event.key !== "ArrowDown")
                    return
                  event.preventDefault()
                  priceEdited.current = true
                  setPriceHint(null)
                  setUnitPrice(stepCents(unitPrice, event.key === "ArrowUp"))
                }}
                onChange={(event) => {
                  priceEdited.current = true
                  setPriceHint(null)
                  setUnitPrice(event.target.value)
                }}
              />
              {priceHint ? (
                <p
                  id="unit-price-hint"
                  className="text-sm text-muted-foreground"
                >
                  {priceHint}
                </p>
              ) : null}
            </div>
            <div className="grid gap-2">
              <Label htmlFor="quantity">Quantidade</Label>
              <FieldInput
                form={form}
                id="quantity"
                name="quantity"
                type="number"
                inputMode="numeric"
                min="1"
                step="1"
                value={quantity}
                required
                onChange={(event) => setQuantity(event.target.value)}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="fees">Custos</Label>
              <FieldInput
                form={form}
                id="fees"
                name="fees"
                type="number"
                inputMode="decimal"
                min="0"
                step="0.00000001"
                value={fees}
                onChange={(event) => setFees(event.target.value)}
              />
            </div>
            {/* With a single portfolio the choice is implicit (portfolioId
                starts on it), so the field would only add noise. */}
            {form.hasPortfolioChoice ? (
              <SearchSelect
                id="trade-portfolio"
                name="portfolio_id"
                error={form.problem("trade-portfolio", !portfolioId)}
                label="Portfólio"
                options={portfolios.map((item) => ({
                  value: String(item.id),
                  label: item.name,
                }))}
                value={portfolioId}
                onChange={form.setPortfolioId}
                onAdd={(suggestion) => form.openDialog("portfolio", suggestion)}
                buttonRef={form.portfolioRef}
              />
            ) : null}
            {accountField}
          </div>
          <dl className="grid grid-cols-2 gap-x-4 border-t pt-4">
            <div>
              <dt className="text-sm text-muted-foreground">Valor bruto</dt>
              <dd className="mt-1 text-lg font-medium tabular-nums">
                <MoneyText
                  text={filled ? investmentMoney(gross, currency) : "—"}
                />
              </dd>
            </div>
            <div>
              <dt className="text-sm text-muted-foreground">
                {operationType === "buy"
                  ? "Desembolso total"
                  : "Receita líquida"}
              </dt>
              <dd className="mt-1 text-lg font-medium tabular-nums">
                <MoneyText
                  text={filled ? investmentMoney(total, currency) : "—"}
                />
              </dd>
            </div>
          </dl>
          <MovementFormError form={form} />
          {shortPending ? (
            <p role="status" className="rounded-lg border px-4 py-3 text-sm">
              {shortMessage()}
            </p>
          ) : null}
          <div className="-mx-4 -mb-4 flex flex-col-reverse gap-2 rounded-b-xl border-t bg-muted/50 p-4 sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="outline"
              disabled={form.pending}
              onClick={onCancel}
            >
              Cancelar
            </Button>
            <Button type="submit" disabled={form.pending}>
              {form.pending
                ? trade
                  ? "Salvando…"
                  : "Registrando…"
                : trade
                  ? shortPending
                    ? "Salvar como venda a descoberto"
                    : "Salvar alterações"
                  : operationType === "buy"
                    ? "Registrar compra"
                    : shortPending
                      ? "Registrar venda a descoberto"
                      : "Registrar venda"}
            </Button>
          </div>
        </fieldset>
      </form>
      <PlaceDialog form={form} />
    </div>
  )
}
