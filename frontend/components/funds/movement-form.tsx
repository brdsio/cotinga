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
import { FundPicker, type PickedFund } from "@/components/funds/picker"
import {
  MovementFormError,
  MovementFormFooter,
  PlaceDialog,
  PlaceFields,
} from "@/components/shared/movement-form-fields"
import { useDebouncedLookup } from "@/hooks/use-debounced-lookup"
import { useDateCleared, useMovementForm } from "@/hooks/use-movement-form"
import { apiErrorMessage } from "@/lib/api-error"
import { movementLabel, pensionRegimes, regimeLabels } from "@/lib/funds/format"
import { historyDate } from "@/lib/investments/history"
import { quantityFormat } from "@/lib/investments/format"
import {
  placeLabel,
  settleChoice,
  severalPortfolios,
  type Place,
} from "@/lib/investments/movement-place"
import type {
  FundMovement,
  FundProduct,
  FundRegime,
  FundSearchItem,
  PortfolioOverview,
  FundAvailable,
  FundQuote,
} from "@/lib/api"
import { api, apiResult } from "@/lib/client"
import { FieldError, FieldInput } from "@/components/shared/field-input"
import type { RegisterLink } from "@/lib/investments/register-link"
import { usePrefilledPick } from "@/hooks/use-prefilled-pick"

type Plan = "PGBL" | "VGBL"
/** Where quotas are held: the portfolio and platform and, in pension, PGBL
 * or VGBL and the table. */
export type PlanChoice = Place & {
  plan: Plan | null
  regime: FundRegime | null
  /** On the detail page: the quotas it holds on the fund's last quota, and
   * what they are worth then. */
  held?: { quantity: string; value: string | null }
}
const planKey = (item: PlanChoice) =>
  `${item.portfolioId}:${item.accountId}:${item.plan}:${item.regime}`
const holdingChoices = (fund: PickedFund | null): PlanChoice[] =>
  (fund?.holdings ?? []).map((item) => ({
    portfolioId: item.portfolio_id,
    accountId: item.investment_account_id,
    plan: item.pension_plan,
    regime: item.tax_regime,
  }))
const planHelp = (plan: Plan | "") =>
  plan === "PGBL"
    ? "O imposto incide sobre todo o valor resgatado."
    : plan === "VGBL"
      ? "O imposto incide só sobre o rendimento."
      : "PGBL e VGBL são planos separados: o resgate sai do plano escolhido."
const today = () => new Date().toLocaleDateString("en-CA")
const FETCHING_QUOTA = "Buscando a cota na CVM…"
/** A FIP reports a quota every four months: the form takes any day and
 * suggests the last report's quota, which the operation may not match. */
const isFip = (fund: PickedFund | null | undefined) => fund?.fund_type === "FIP"
const quotaSource = (date: string, fip: boolean) =>
  fip
    ? `Marcação de ${historyDate(date)} na CVM; a cota da operação pode ser outra`
    : `Cota de ${historyDate(date)} na CVM`

/** A dialog with the form opens on the fund, or on the date when the fund
 * is the page's and cannot change. */
export function focusFund() {
  return (
    document.getElementById("fund-picker") ??
    document.getElementById("fund-date")
  )
}

export function FundMovementForm({
  product,
  initialOverview,
  initialPortfolioId,
  initialAccountId,
  initialFund,
  initialPlan,
  initialRegime,
  plans,
  lastQuota,
  movement,
  prefill,
  onComplete,
  onCancel,
  onPendingChange,
}: {
  product: FundProduct
  initialOverview: PortfolioOverview
  initialPortfolioId?: number
  initialAccountId?: number
  /** The fund of the detail page: chosen, and it cannot change. */
  initialFund?: PickedFund
  /** Pension: the plan and table of the last contribution. A fund's table
   * is not chosen: the server takes it from CVM's registry. */
  initialPlan?: Plan | null
  initialRegime?: FundRegime | null
  /** On the detail page: where the quotas are held. A pension movement, and
   * a fund's redemption, goes to one of them, with its platform (and PGBL
   * or VGBL and table) fixed. */
  plans?: PlanChoice[]
  /** On the detail page: the fund's last quota, already known there. The
   * form opens on it and asks the server for nothing. */
  lastQuota?: { date: string; quota: string }
  movement?: FundMovement
  /** An address's fields (`/investments?register=funds&...`): the form
   * opens filled, the fund picked, and still waits for its button. */
  prefill?: RegisterLink
  onComplete?: (saved: FundMovement) => void | Promise<void>
  onCancel?: () => void
  onPendingChange?: (pending: boolean) => void
}) {
  const { investmentMoney } = useMoney()
  const pension = product === "pension"
  // A pension movement opens on the plan held when there is just one.
  const firstPlan =
    pension && !movement && plans?.length === 1 ? plans[0] : undefined
  const initialPlans =
    pension && !movement && plans && plans.length > 0 ? plans : null
  const form = useMovementForm<FundMovement>({
    initialOverview,
    initialPortfolioId,
    initialAccountId,
    movementPlace: movement,
    place: initialPlans
      ? {
          portfolioId: String(firstPlan?.portfolioId ?? ""),
          accountId: String(firstPlan?.accountId ?? ""),
        }
      : undefined,
    editing: movement,
    onComplete,
    onPendingChange,
  })
  const { portfolios, accounts, portfolioId, accountId } = form
  const [fund, setFund] = useState<PickedFund | null>(initialFund ?? null)
  const [type, setType] = useState<"subscription" | "redemption">(
    movement?.movement_type ??
      (prefill?.operation === "sell" ? "redemption" : "subscription")
  )
  // Known from the detail page: no movement comes after it, so the form
  // opens on it, with its quota. A FIP's repeats its last report: the form
  // asks for the report's date.
  const known =
    initialFund && !movement && !isFip(initialFund) ? lastQuota : undefined
  const [day, setDay] = useState(
    movement?.movement_date ??
      prefill?.date ??
      (known && known.date < today() ? known.date : lastWeekday())
  )
  const opensOnKnown = !!known && day === known.date
  const [quota, setQuota] = useState(
    movement?.quota ?? prefill?.price ?? (opensOnKnown ? known.quota : "")
  )
  // The quota's line is there from the start while CVM's is on its way, so
  // the dialog does not grow when it arrives.
  const [quotaHint, setQuotaHint] = useState<string | null>(
    opensOnKnown
      ? `Cota de ${historyDate(known.date)} na CVM`
      : initialFund && !movement
        ? FETCHING_QUOTA
        : null
  )
  // A quota the address brings is the investor's: CVM's does not replace it.
  const quotaEdited = useRef(!!movement || !!prefill?.price)
  // The fund and day whose quota the field shows: asked again only for
  // another one.
  const quotaFor = useRef(
    opensOnKnown && initialFund ? `${initialFund.key}|${known.date}` : null
  )
  const [amount, setAmount] = useState(
    movement
      ? String(Number(movement.amount).toFixed(2))
      : (prefill?.amount ?? "")
  )
  const [redeemAll, setRedeemAll] = useState(false)
  const [available, setAvailable] = useState<{
    quantity: string
    value: string | null
  } | null>(null)
  const [regime, setRegime] = useState<FundRegime | "">(
    !pension
      ? ""
      : initialPlans
        ? (firstPlan?.regime ?? "")
        : (movement?.tax_regime ?? initialRegime ?? prefill?.regime ?? "")
  )
  const [plan, setPlan] = useState<Plan | "">(
    initialPlans
      ? (firstPlan?.plan ?? "")
      : (movement?.pension_plan ?? initialPlan ?? prefill?.plan ?? "")
  )
  const [withholding, setWithholding] = useState(
    movement && Number(movement.withholding_tax) ? movement.withholding_tax : ""
  )
  const [iof, setIof] = useState(
    movement && Number(movement.iof) ? movement.iof : ""
  )
  // IR and IOF follow the estimate until the investor types them; an edit
  // keeps what was saved.
  const [taxEdited, setTaxEdited] = useState(!!movement)
  const [iofEdited, setIofEdited] = useState(!!movement)
  const [fundError, setFundError] = useState<string | null>(null)
  const redemption = type === "redemption"
  // A redemption from the menu picks among the funds held.
  const heldOnly = redemption && !initialFund && !movement
  // Where the movement may go, or null when any portfolio and platform will
  // do: a redemption only where the fund has quotas (none listed until the
  // fund is chosen), a pension contribution on the detail page only to the
  // plans held.
  const choicesFor = (
    next: "subscription" | "redemption",
    nextFund: PickedFund | null
  ): PlanChoice[] | null => {
    if (movement) return null
    if (next === "subscription") return initialPlans
    if (!initialFund) return holdingChoices(nextFund)
    return plans && plans.length > 0 ? plans : null
  }
  const fixedPlans = choicesFor(type, fund)
  // One plan comes chosen; among several, the investor picks it.
  const onlyPlan = fixedPlans?.length === 1 ? fixedPlans[0] : undefined
  const isChosen = (item: PlanChoice) =>
    String(item.portfolioId) === portfolioId &&
    String(item.accountId) === accountId &&
    (item.plan ?? "") === plan &&
    (!pension || item.regime === regime)
  /** Keeps the plan chosen when it is still a choice; else takes the only
   * one, or none. */
  function settlePlan(choices: PlanChoice[] | null) {
    if (!choices) return
    const next = settleChoice(choices, isChosen)
    form.setPlace(next)
    if (pension) {
      setPlan(next?.plan ?? "")
      setRegime(next?.regime ?? "")
    }
  }
  // The last quota CVM has for the fund (null when it has none): no movement
  // comes after it.
  const [lastQuote, setLastQuote] = useState<{
    key: string
    date: string | null
  } | null>(
    known && initialFund ? { key: initialFund.key, date: known.date } : null
  )
  const fip = isFip(fund)
  // A FIP takes any day, with or without a report.
  const lastKnown = !!fund && (fip || lastQuote?.key === fund.key)
  const maxDay = lastKnown && !fip ? (lastQuote?.date ?? undefined) : undefined

  // The quota of the day from CVM, unless the investor typed one. It waits
  // for the last quota, which may move the day back to it.
  const quotaWanted = fund && day && lastKnown ? `${fund.key}|${day}` : null
  useDebouncedLookup(quotaWanted, {
    // A quota the investor typed, or the one already fetched for this day, stays.
    fetch: (signal) =>
      quotaEdited.current || quotaFor.current === quotaWanted
        ? null
        : apiResult<FundQuote>(
            `/api/funds/quote?key=${encodeURIComponent(fund!.key)}&date=${day}`,
            { signal }
          ),
    apply: (response) => {
      if (!response || quotaEdited.current) return
      const body = response.body
      if (!response.ok || !body) {
        quotaFor.current = null
        setQuota("")
        setQuotaHint(
          apiErrorMessage(body, "Informe a cota do extrato da plataforma.")
        )
        return
      }
      quotaFor.current = quotaWanted
      setQuota(body.suggested_quota)
      setQuotaHint(quotaSource(body.quote_date, fip))
    },
    // The investor can always type the quota.
    failed: () =>
      setQuotaHint((hint) => (hint === FETCHING_QUOTA ? null : hint)),
  })

  // A date left incomplete takes away the previous day's hint and what was
  // available, after the same pause the date's own error waits for.
  useDateCleared(day, () => {
    setQuotaHint(null)
    setAvailable(null)
  })

  useDebouncedLookup(
    fund && !fip && lastQuote?.key !== fund.key ? fund.key : null,
    {
      delay: 0,
      fetch: async (signal): Promise<FundQuote | null> => {
        try {
          const response = await apiResult<FundQuote>(
            `/api/funds/last-quote?key=${encodeURIComponent(fund!.key)}`,
            { signal }
          )
          return response.ok ? response.body : null
        } catch {
          if (signal.aborted) throw new Error("aborted")
          return null // Without it, the calendar stops at today.
        }
      },
      apply: (found) => {
        const key = fund!.key
        setLastQuote({ key, date: found?.quote_date ?? null })
        if (!found) return
        const last = found
        // A day already chosen after it moves back to it, with its quota.
        setDay((current) => {
          if (current && current > last.quote_date) {
            quotaEdited.current = false
            quotaFor.current = `${key}|${last.quote_date}`
            setQuota(last.suggested_quota)
            setQuotaHint(`Cota de ${historyDate(last.quote_date)} na CVM`)
            setAvailable(null)
            return last.quote_date
          }
          return current
        })
      },
    }
  )

  // What a redemption can take that day, for "Resgatar tudo", and the tax
  // it withholds, for "IR retido". Until it arrives, its line says it is on
  // its way, so the dialog does not grow; when it cannot come, it goes.
  const availableAsked =
    redemption &&
    !!fund &&
    !!day &&
    !!portfolioId &&
    !!accountId &&
    (!pension || (!!plan && !!regime))
  // The plan and day whose figures could not come.
  const availableKey = [
    fund?.key,
    day,
    portfolioId,
    accountId,
    plan,
    regime,
  ].join("|")
  const [availableFailed, setAvailableFailed] = useState<string | null>(null)
  // On the detail page's last quota, the plan's quotas are known there; the
  // server is asked only for the tax, once there is an amount.
  const seeded =
    (!movement && known && day === known.date
      ? plans?.find(isChosen)?.held
      : undefined) ?? null
  const taxAsked = Number(quota) > 0 && (redeemAll || Number(amount) > 0)
  const seededOnly = !!seeded && !taxAsked
  const availableQuery = (() => {
    if (!availableAsked || !fund || seededOnly) return null
    const query = new URLSearchParams({
      key: fund.key,
      date: day,
      portfolio_id: portfolioId,
      investment_account_id: accountId,
    })
    if (pension) {
      query.set("plan", plan)
      query.set("regime", regime)
    }
    if (movement) query.set("movement_id", String(movement.id))
    if (Number(quota) > 0) {
      query.set("quota", quota)
      if (redeemAll) query.set("redeem_all", "true")
      else if (Number(amount) > 0)
        query.set("amount", Number(amount).toFixed(2))
    }
    return query
  })()
  useDebouncedLookup(availableQuery?.toString() ?? null, {
    fetch: (signal) =>
      apiResult<FundAvailable>("/api/funds/available", {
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
      if (!taxEdited) setWithholding(body.tax ?? "")
      if (!pension && !iofEdited) setIof(body.iof ?? "")
    },
    // Optional: the investor can type the amount and the tax.
    failed: () => setAvailableFailed(availableKey),
  })

  // What the line shows: the known quotas until the server's figures come.
  const figures = seeded && (seededOnly || !available) ? seeded : available
  const availableComing =
    availableAsked && !figures && availableFailed !== availableKey
  const heldQuotas = figures ? Number(figures.quantity) : null
  const quotas = redeemAll
    ? heldQuotas
    : Number(amount) > 0 && Number(quota) > 0
      ? Number(amount) / Number(quota)
      : null
  const gross = redeemAll
    ? heldQuotas != null && Number(quota) > 0
      ? heldQuotas * Number(quota)
      : null
    : Number(amount) > 0
      ? Number(amount)
      : null
  const net =
    gross == null
      ? null
      : gross - (Number(withholding) || 0) - (pension ? 0 : Number(iof) || 0)
  const chosenRegime = pensionRegimes.find((item) => item.value === regime)
  const withPortfolio = severalPortfolios(fixedPlans)
  const planLabel = (item: PlanChoice) =>
    [
      placeLabel(item, portfolios, accounts, withPortfolio),
      item.plan,
      item.regime && pension ? regimeLabels[item.regime] : null,
    ]
      .filter(Boolean)
      .join(" · ")
  const chosenPlan = fixedPlans?.find(isChosen)
  // A pension plan is its platform, PGBL or VGBL and table; a fund's, the
  // platform (and the portfolio, among several).
  const choiceLabel = pension
    ? "Plano"
    : withPortfolio
      ? "Portfólio e plataforma"
      : "Plataforma"

  // The fund the address names, picked as the investor would pick it.
  usePrefilledPick<FundSearchItem>(
    initialFund || movement ? undefined : prefill?.asset,
    {
      search: async (signal) => {
        const query = new URLSearchParams({ product })
        if (heldOnly) query.set("held", "true")
        else query.set("q", prefill?.asset ?? "")
        const result = await api<{ ready?: boolean; items: FundSearchItem[] }>(
          `/api/funds/search?${query}`,
          { signal }
        )
        return heldOnly || result.ready !== false ? result.items : null
      },
      codes: (item) => [item.cnpj, item.key],
      names: (item) => [item.name, item.full_name, item.fund_name],
      pick: (item) => chooseFund(item, { keepQuota: !!prefill?.price }),
      missed: setFundError,
    }
  )

  function chooseFund(
    next: FundSearchItem,
    { keepQuota = false }: { keepQuota?: boolean } = {}
  ) {
    if (next.key !== fund?.key && !keepQuota) {
      quotaEdited.current = false
      setQuota("")
      setQuotaHint(FETCHING_QUOTA)
      setAvailable(null)
      setRedeemAll(false)
    }
    setFund(next)
    setFundError(null)
    if (heldOnly) settlePlan(holdingChoices(next))
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (form.pending) return
    const ready = form.check(event, {
      "fund-picker": !fund && "Escolha o fundo pela busca.",
      "fund-plan":
        fund &&
        fixedPlans &&
        !chosenPlan &&
        (pension ? "Escolha o plano." : "Escolha a plataforma."),
      "pension-plan":
        pension && !fixedPlans && !plan && "Informe o plano: PGBL ou VGBL.",
      "fund-regime":
        pension && !fixedPlans && !regime && "Informe a tabela do imposto.",
      "fund-amount":
        !redeemAll &&
        !(Number(amount) > 0) &&
        (redemption
          ? "Informe o valor bruto do resgate."
          : "Informe o valor da movimentação."),
    })
    if (!ready || !fund) return
    await form.save({
      path: "/api/funds/movements",
      body: {
        portfolio_id: Number(portfolioId),
        investment_account_id: Number(accountId),
        product,
        fund_key: fund.key,
        movement_type: type,
        movement_date: day,
        quota,
        amount: redeemAll ? null : Number(amount).toFixed(2),
        redeem_all: redeemAll,
        tax_regime: pension ? regime : null,
        pension_plan: pension ? plan : null,
        withholding_tax: redemption
          ? (Number(withholding) || 0).toFixed(2)
          : "0",
        iof: redemption && !pension ? (Number(iof) || 0).toFixed(2) : "0",
      },
      invalid: "Confira os campos: data, cota e valor devem ser válidos.",
      failed: "Não foi possível salvar a movimentação.",
    })
  }

  const title = movement
    ? "Editar movimentação"
    : pension
      ? "Registrar movimentação em previdência"
      : "Registrar movimentação em fundo"
  const purpose = movement
    ? "Corrija os dados desta movimentação. A posição será recalculada."
    : pension
      ? "Aportes e resgates de PGBL e VGBL, pelo fundo em que o plano investe."
      : "Aplicações e resgates em fundos de investimento."
  const amountLabel = redemption
    ? "Valor bruto do resgate"
    : pension
      ? "Valor do aporte"
      : "Valor aplicado"
  return (
    <div className="grid w-full max-w-3xl gap-4">
      <header className="grid gap-1">
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>{purpose}</DialogDescription>
      </header>
      <form className="grid gap-6" {...form.formProps} onSubmit={submit}>
        <fieldset
          disabled={form.pending || form.dialogPending}
          className="grid min-w-0 gap-6"
        >
          <Tabs
            value={type}
            onValueChange={(value) => {
              const next = value as "subscription" | "redemption"
              setType(next)
              setRedeemAll(false)
              setAvailable(null)
              // A redemption from the menu starts from the funds held.
              const nextFund =
                next === "redemption" && !initialFund && !movement ? null : fund
              if (nextFund !== fund) {
                setFund(null)
                quotaEdited.current = false
                setQuota("")
                setQuotaHint(null)
              }
              const choices = choicesFor(next, nextFund)
              if (choices) settlePlan(choices)
              else if (fixedPlans) {
                // Back to any portfolio and platform: those it opened on.
                form.resetPlace()
              }
            }}
          >
            <TabsList aria-label="Tipo de movimentação">
              <TabsTrigger value="subscription">
                {movementLabel("subscription", product)}
              </TabsTrigger>
              <TabsTrigger value="redemption">Resgate</TabsTrigger>
            </TabsList>
          </Tabs>
          <div className="grid items-start gap-x-4 gap-y-6 sm:grid-cols-2">
            <FundPicker
              id="fund-picker"
              product={product}
              value={fund}
              onChange={(item) => chooseFund(item)}
              error={fundError ?? form.problem("fund-picker", !fund)}
              locked={!!initialFund}
              held={heldOnly}
            />
            {fixedPlans ? (
              onlyPlan ? (
                <div className="grid gap-2 sm:col-span-2">
                  <span className="text-sm leading-none font-medium">
                    {choiceLabel}
                  </span>
                  <p className="grid min-w-0">
                    <span className="truncate">{planLabel(onlyPlan)}</span>
                    {pension ? (
                      <span className="text-sm text-muted-foreground">
                        {planHelp(onlyPlan.plan ?? "")}
                      </span>
                    ) : null}
                  </p>
                </div>
              ) : (
                <div className="grid gap-2 sm:col-span-2">
                  <Label htmlFor="fund-plan">{choiceLabel}</Label>
                  <Select
                    name="holding"
                    value={chosenPlan ? planKey(chosenPlan) : null}
                    items={fixedPlans.map((item) => ({
                      value: planKey(item),
                      label: planLabel(item),
                    }))}
                    onValueChange={(value) => {
                      const next = fixedPlans.find(
                        (item) => planKey(item) === value
                      )
                      if (!next) return
                      form.setPlace(next)
                      if (pension) {
                        setPlan(next.plan ?? "")
                        setRegime(next.regime ?? "")
                      }
                      setAvailable(null)
                      setRedeemAll(false)
                    }}
                    disabled={fixedPlans.length === 0}
                  >
                    <SelectTrigger
                      id="fund-plan"
                      aria-required="true"
                      {...form.invalid(
                        "fund-plan",
                        !chosenPlan,
                        "fund-plan-help"
                      )}
                      className="w-full"
                    >
                      <SelectValue
                        placeholder={
                          fixedPlans.length === 0
                            ? "Escolha antes o fundo"
                            : pension
                              ? "Escolha o plano"
                              : "Escolha a plataforma"
                        }
                      />
                    </SelectTrigger>
                    <SelectContent>
                      {fixedPlans.map((item) => (
                        <SelectItem key={planKey(item)} value={planKey(item)}>
                          {planLabel(item)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <FieldError
                    id="fund-plan"
                    message={form.problem("fund-plan", !chosenPlan)}
                  />
                  <p
                    id="fund-plan-help"
                    className="text-sm text-muted-foreground"
                  >
                    {pension
                      ? chosenPlan
                        ? planHelp(chosenPlan.plan ?? "")
                        : "Cada plano é uma plataforma, PGBL ou VGBL e tabela: a movimentação vai só para o escolhido."
                      : "Só as plataformas com cotas deste fundo."}
                  </p>
                </div>
              )
            ) : null}
            <div className="grid gap-2">
              <Label htmlFor="fund-date">Data da cotização</Label>
              <TradeDatePicker
                id="fund-date"
                problem={form.problem("fund-date")}
                name="movement_date"
                value={day}
                calendar={fip ? "any" : "B3"}
                max={maxDay}
                maxReason={
                  maxDay
                    ? `A CVM tem a cota deste fundo até ${historyDate(maxDay)}.`
                    : undefined
                }
                onChange={(value) => {
                  // The hint and what is available stay until the new day's
                  // arrive, so the form does not jump while the date is typed.
                  if (value !== day) quotaEdited.current = false
                  setDay(value)
                }}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="fund-quota">Cota</Label>
              <FieldInput
                form={form}
                id="fund-quota"
                name="quota"
                type="number"
                inputMode="decimal"
                min="0.000000000001"
                step="any"
                required
                value={quota}
                aria-describedby={quotaHint ? "fund-quota-hint" : undefined}
                onChange={(event) => {
                  quotaEdited.current = true
                  quotaFor.current = null
                  setQuotaHint(null)
                  setQuota(event.target.value)
                }}
              />
              {quotaHint ? (
                <p
                  id="fund-quota-hint"
                  className="text-sm text-muted-foreground"
                >
                  {quotaHint}
                </p>
              ) : null}
            </div>
            <div className="grid gap-2">
              <Label htmlFor="fund-amount">{amountLabel}</Label>
              <FieldInput
                form={form}
                id="fund-amount"
                name="amount"
                type="number"
                inputMode="decimal"
                min="0.01"
                step="0.01"
                required={!redeemAll}
                value={redeemAll && gross != null ? gross.toFixed(2) : amount}
                readOnly={redeemAll}
                aria-describedby={
                  redemption && (figures || availableComing)
                    ? "fund-available"
                    : undefined
                }
                onChange={(event) => {
                  setRedeemAll(false)
                  setAmount(event.target.value)
                }}
              />
              {redemption && figures ? (
                <div
                  id="fund-available"
                  className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground"
                >
                  <span>
                    {Number(figures.quantity) > 0
                      ? `Disponível: ${quantityFormat.format(Number(figures.quantity))} cotas${figures.value != null ? ` (${investmentMoney(figures.value, "BRL")})` : ""}`
                      : "Nenhuma cota disponível nesta data."}
                  </span>
                  {Number(figures.quantity) > 0 ? (
                    <Button
                      type="button"
                      variant="link"
                      size="sm"
                      className="h-auto p-0"
                      aria-pressed={redeemAll}
                      onClick={() => setRedeemAll(!redeemAll)}
                    >
                      {redeemAll ? "Informar valor" : "Resgatar tudo"}
                    </Button>
                  ) : null}
                </div>
              ) : availableComing ? (
                <p
                  id="fund-available"
                  className="text-sm text-muted-foreground"
                >
                  Buscando quantidade de cotas…
                </p>
              ) : null}
            </div>
            {redemption ? (
              <>
                <div className="grid gap-2">
                  <Label htmlFor="fund-withholding">IR retido</Label>
                  <FieldInput
                    form={form}
                    id="fund-withholding"
                    name="withholding_tax"
                    type="number"
                    inputMode="decimal"
                    min="0"
                    step="0.01"
                    value={withholding}
                    aria-describedby="fund-withholding-help"
                    onChange={(event) => {
                      setTaxEdited(true)
                      setWithholding(event.target.value)
                    }}
                  />
                  <p
                    id="fund-withholding-help"
                    className="text-sm text-muted-foreground"
                  >
                    {taxEdited
                      ? "Como no extrato da plataforma."
                      : "Estimado pelo Cotinga. Ajuste se o extrato da plataforma trouxer outro valor."}
                  </p>
                </div>
                {!pension ? (
                  <div className="grid gap-2">
                    <Label htmlFor="fund-iof">IOF</Label>
                    <FieldInput
                      form={form}
                      id="fund-iof"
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
              </>
            ) : null}
            {fixedPlans ? null : (
              <>
                <PlaceFields idPrefix="fund" form={form} />
                {pension ? (
                  <div className="grid gap-2">
                    <Label htmlFor="pension-plan">Plano</Label>
                    <Select
                      name="pension_plan"
                      value={plan || null}
                      items={[
                        { value: "PGBL", label: "PGBL" },
                        { value: "VGBL", label: "VGBL" },
                      ]}
                      onValueChange={(value) => value && setPlan(value as Plan)}
                    >
                      <SelectTrigger
                        id="pension-plan"
                        aria-required="true"
                        {...form.invalid(
                          "pension-plan",
                          !plan,
                          "pension-plan-help"
                        )}
                        className="w-full"
                      >
                        <SelectValue placeholder="Escolha o plano" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="PGBL">PGBL</SelectItem>
                        <SelectItem value="VGBL">VGBL</SelectItem>
                      </SelectContent>
                    </Select>
                    <FieldError
                      id="pension-plan"
                      message={form.problem("pension-plan", !plan)}
                    />
                    <p
                      id="pension-plan-help"
                      className="text-sm text-muted-foreground"
                    >
                      {planHelp(plan)}
                    </p>
                  </div>
                ) : null}
              </>
            )}
            {pension && !fixedPlans ? (
              <div className="grid gap-2">
                <Label htmlFor="fund-regime">Tabela do imposto</Label>
                <Select
                  name="tax_regime"
                  value={regime || null}
                  items={pensionRegimes.map((item) => ({
                    value: item.value,
                    label: item.label,
                  }))}
                  onValueChange={(value) => {
                    if (!value) return
                    setRegime(value as FundRegime)
                  }}
                >
                  <SelectTrigger
                    id="fund-regime"
                    aria-required="true"
                    {...form.invalid(
                      "fund-regime",
                      !regime,
                      chosenRegime ? "fund-regime-help" : undefined
                    )}
                    className="w-full"
                  >
                    <SelectValue placeholder="Escolha a tabela" />
                  </SelectTrigger>
                  <SelectContent>
                    {pensionRegimes.map((item) => (
                      <SelectItem key={item.value} value={item.value}>
                        {item.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <FieldError
                  id="fund-regime"
                  message={form.problem("fund-regime", !regime)}
                />
                {chosenRegime ? (
                  <p
                    id="fund-regime-help"
                    className="text-sm text-muted-foreground"
                  >
                    {chosenRegime.detail}
                  </p>
                ) : null}
              </div>
            ) : null}
          </div>
          <dl className="grid grid-cols-2 gap-x-4 border-t pt-4">
            <div>
              <dt className="text-sm text-muted-foreground">Cotas</dt>
              <dd className="mt-1 text-lg font-medium tabular-nums">
                {quotas != null ? quantityFormat.format(quotas) : "—"}
              </dd>
            </div>
            <div>
              <dt className="text-sm text-muted-foreground">
                {redemption ? "Valor líquido" : amountLabel}
              </dt>
              <dd className="mt-1 text-lg font-medium tabular-nums">
                <MoneyText
                  text={
                    (redemption ? net : gross) != null
                      ? investmentMoney(redemption ? net : gross, "BRL")
                      : "—"
                  }
                />
              </dd>
            </div>
          </dl>
          <MovementFormError form={form} />
          <MovementFormFooter
            form={form}
            editing={!!movement}
            action={`Registrar ${movementLabel(type, product).toLocaleLowerCase("pt-BR")}`}
            onCancel={onCancel}
          />
        </fieldset>
      </form>
      <PlaceDialog form={form} />
    </div>
  )
}
