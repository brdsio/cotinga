"use client"

import { type FormEvent, useEffect, useRef, useState } from "react"
import { useRouter } from "next/navigation"
import { DATE_FEEDBACK_DELAY } from "@/components/shared/trade-date-picker"
import type {
  InvestmentAccount,
  PortfolioItem,
  PortfolioOverview,
} from "@/lib/api"
import { apiErrorMessage } from "@/lib/api-error"
import {
  errorProps,
  focusField,
  focusWhenEnabled,
  inputMessage,
  refusedFields,
  type FieldErrors,
} from "@/lib/shared/field-errors"
import { apiResult, type ApiResult } from "@/lib/client"
import {
  movementRequest,
  openingPlace,
  type Place,
} from "@/lib/investments/movement-place"
import { notifyMovementsChanged } from "@/lib/investments/movements-events"

export type RelatedDialog = {
  kind: "portfolio" | "account"
  suggestion: string
}

export type MovementFormOptions<Saved> = {
  initialOverview: PortfolioOverview
  /** The page's context: where a new movement goes by default. */
  initialPortfolioId?: number | null
  initialAccountId?: number | null
  /** The movement edited (or repeated): the form opens on its place. */
  movementPlace?: { portfolio_id: number; investment_account_id: number }
  /** Opens here instead, whatever the context (a pension plan's). */
  place?: { portfolioId: string; accountId: string }
  /** The movement being edited: PATCH with its version. */
  editing?: { id: number; version: number }
  onComplete?: (saved: Saved) => void | Promise<void>
  onPendingChange?: (pending: boolean) => void
  /** Without ``onComplete``, what follows the save (``router.refresh()``). */
  afterSave?: () => void
}

export type SaveRequest = {
  /** The collection's path; the edited movement's id is appended. */
  path: string
  body: Record<string, unknown>
  /** The message of a 422 without a `detail`. */
  invalid: string
  /** The message of any other refusal without a `detail`. */
  failed: string
  /** A refusal the form handles itself (a short sale to confirm): true
   * when handled, and no error is shown. */
  refused?: (result: ApiResult<unknown>) => boolean
  onSaved?: (saved: unknown) => void
  /** Status lines start following the new data at once. Bank titles have
   * no market data to follow. */
  marketData?: boolean
}

const OFFLINE = "Não foi possível conectar ao Cotinga."

export type MovementSaveOptions<Saved> = Pick<
  MovementFormOptions<Saved>,
  "editing" | "onComplete" | "onPendingChange" | "afterSave"
>

/** The save alone, for a form without portfolio and platform fields (a
 * coupon typed from the statement): one submission id per mount, PATCH
 * with the version when editing, pending and error, and what follows. */
export function useMovementSave<Saved>({
  editing,
  onComplete,
  onPendingChange,
  afterSave,
}: MovementSaveOptions<Saved>) {
  const router = useRouter()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const submissionId = useRef(crypto.randomUUID())
  // What is wrong with each field, by its id, until it is corrected.
  const [problems, setProblems] = useState<FieldErrors>({})
  const element = useRef<HTMLFormElement | null>(null)

  /** What is wrong with a field, while it is still `wrong`. */
  function problem(id: string, wrong = true) {
    return wrong ? problems[id] : undefined
  }

  /** What ties a field that is not a `FieldInput` to its `FieldError`,
   * besides its own help text. */
  function invalid(id: string, wrong = true, help?: string) {
    return errorProps(!!problem(id, wrong), `${id}-problem`, help)
  }

  /** Each field says what is wrong with it and the first one, in the
   * reading order, takes the focus. */
  function show(found: FieldErrors) {
    setProblems(found)
    const [first] = Object.keys(found)
      .flatMap((id) => document.getElementById(id) ?? [])
      .sort((one, other) =>
        one.compareDocumentPosition(other) & Node.DOCUMENT_POSITION_FOLLOWING
          ? -1
          : 1
      )
    if (first) focusField(first.id)
    return first
  }

  /** Whether the form can be sent. Every field missing or wrong says so at
   * once: the inputs, by their own rules, and what only the form knows
   * (`missing`: a choice not made yet), by the field's id. */
  function check(
    event: FormEvent<HTMLFormElement> | undefined,
    missing: Record<string, string | false | null | undefined> = {}
  ) {
    element.current = event?.currentTarget ?? element.current
    setError(null)
    const found: FieldErrors = {}
    for (const [id, message] of Object.entries(missing))
      if (message) found[id] = message
    for (const input of element.current?.elements ?? [])
      if (
        input instanceof HTMLInputElement &&
        input.id &&
        !found[input.id] &&
        !input.checkValidity()
      )
        found[input.id] = inputMessage(input)
    // Without its field on the screen, the message is the form's.
    const stray = Object.keys(found).find((id) => !document.getElementById(id))
    if (stray) setError(found[stray])
    show(found)
    return Object.keys(found).length === 0
  }

  /** The fields check themselves in `check`; typing clears a field's error. */
  const formProps = {
    noValidate: true,
    onChange: (event: FormEvent<HTMLFormElement>) => {
      const { id } = event.target as HTMLInputElement
      if (problems[id])
        setProblems((current) =>
          Object.fromEntries(
            Object.entries(current).filter(([field]) => field !== id)
          )
        )
    },
  }

  /** Saves the movement and, once saved, tells whoever opened the form.
   * The validation comes before: the form's. Returns what was saved, or
   * null when it was refused (the error is set, unless handled). */
  async function save(request: SaveRequest): Promise<Saved | null> {
    setError(null)
    setProblems({})
    setPending(true)
    onPendingChange?.(true)
    // Disabling the fields while saving drops the focus: a refusal gives it
    // back, so the investor goes on from where they were.
    const focused = document.activeElement
    let refusal = true
    let marked = false
    try {
      const target = movementRequest(
        request.path,
        editing,
        submissionId.current
      )
      const result = await apiResult<Saved>(target.path, {
        method: target.method,
        body: { ...request.body, ...target.identity },
      })
      if (!result.ok) {
        if (request.refused?.(result)) return null
        const { fields, general } = refusedFields(result.body)
        // The fields carry the API's names; one the form does not show is
        // left to the form's error.
        const found: FieldErrors = {}
        for (const input of element.current?.elements ?? [])
          if (
            input instanceof HTMLInputElement &&
            input.id &&
            // Not the hidden input of a combobox or select.
            input.ariaHidden !== "true" &&
            fields[input.name]
          )
            found[input.id] = fields[input.name]
        marked = !!show(found)
        if (!marked || general)
          setError(
            general ??
              apiErrorMessage(
                result.body,
                result.status === 422 ? request.invalid : request.failed
              )
          )
        return null
      }
      refusal = false
      const saved = result.body as Saved
      request.onSaved?.(saved)
      // Status lines start following the new data at once.
      if (request.marketData !== false)
        window.dispatchEvent(new Event("cotinga:market-data"))
      notifyMovementsChanged()
      // Whoever opened the form reloads what it shows; asking the server to
      // render the whole page again only delays that.
      if (onComplete) await onComplete(saved)
      else if (afterSave) afterSave()
      else router.refresh()
      return saved
    } catch {
      setError(OFFLINE)
      return null
    } finally {
      setPending(false)
      onPendingChange?.(false)
      if (refusal && !marked && focused instanceof HTMLElement)
        focusWhenEnabled(() => focused)
    }
  }

  return {
    pending,
    error,
    setError,
    problem,
    invalid,
    check,
    formProps,
    save,
  }
}

/** What every movement form does the same way: the portfolio and platform
 * (with the dialogs that add one), the save with its pending and error
 * state, and what follows a save. The fields are the form's. */
export function useMovementForm<Saved>({
  initialOverview,
  initialPortfolioId,
  initialAccountId,
  movementPlace,
  place,
  editing,
  onComplete,
  onPendingChange,
  afterSave,
}: MovementFormOptions<Saved>) {
  const saving = useMovementSave<Saved>({
    editing,
    onComplete,
    onPendingChange,
    afterSave,
  })
  const applicable = initialOverview.accounts.filter(
    (item) => item.default_currency === "BRL"
  )
  const [portfolios, setPortfolios] = useState(initialOverview.portfolios)
  const [accounts, setAccounts] = useState(applicable)
  const opening =
    place ??
    openingPlace(
      movementPlace,
      { portfolioId: initialPortfolioId, accountId: initialAccountId },
      initialOverview.portfolios,
      applicable
    )
  const [portfolioId, setPortfolioId] = useState(opening.portfolioId)
  const [accountId, setAccountId] = useState(opening.accountId)
  const portfolioRef = useRef<HTMLButtonElement>(null)
  const accountRef = useRef<HTMLButtonElement>(null)
  const [dialog, setDialog] = useState<RelatedDialog | null>(null)
  const [dialogPending, setDialogPending] = useState(false)
  const [dialogError, setDialogError] = useState<string | null>(null)

  /** `saving.check`, with the portfolio and the platform among the fields
   * (where the form shows them). */
  function check(
    event: FormEvent<HTMLFormElement> | undefined,
    missing: Parameters<typeof saving.check>[1] = {}
  ) {
    const portfolioField = portfolioRef.current?.id
    const accountField = accountRef.current?.id
    return saving.check(event, {
      ...(portfolioField && {
        [portfolioField]: !portfolioId && "Escolha o portfólio.",
      }),
      ...(accountField && {
        [accountField]: !accountId && "Escolha a plataforma.",
      }),
      ...missing,
    })
  }

  /** The place chosen, or none. */
  function setPlace(next: Place | null) {
    setPortfolioId(next ? String(next.portfolioId) : "")
    setAccountId(next ? String(next.accountId) : "")
  }

  /** Back to any portfolio and platform: those the form opened on. */
  function resetPlace() {
    setPortfolioId(
      String(
        initialPortfolioId ?? (portfolios.length === 1 ? portfolios[0].id : "")
      )
    )
    setAccountId(
      String(initialAccountId ?? (accounts.length === 1 ? accounts[0].id : ""))
    )
  }

  function refocus(kind: RelatedDialog["kind"]) {
    focusWhenEnabled(
      () => (kind === "portfolio" ? portfolioRef : accountRef).current
    )
  }

  function openDialog(kind: RelatedDialog["kind"], suggestion: string) {
    setDialog({ kind, suggestion })
  }

  function closeDialog() {
    if (dialogPending) return
    const kind = dialog?.kind
    setDialog(null)
    setDialogError(null)
    if (kind) refocus(kind)
  }

  async function saveRelated(name: string) {
    if (!dialog || dialogPending) return
    setDialogPending(true)
    setDialogError(null)
    try {
      const isPortfolio = dialog.kind === "portfolio"
      const response = await apiResult(
        isPortfolio ? "/api/portfolios" : "/api/accounts",
        {
          method: "POST",
          body: isPortfolio
            ? { name }
            : {
                institution_name: name,
                default_currency: "BRL",
                nickname: null,
              },
        }
      )
      if (!response.ok) {
        setDialogError(
          isPortfolio && response.status === 409
            ? "Já existe um portfólio com este nome."
            : "Não foi possível salvar."
        )
        return
      }
      if (isPortfolio) {
        const saved = response.body as PortfolioItem
        setPortfolios((current) => [...current, saved])
        setPortfolioId(String(saved.id))
      } else {
        const saved = response.body as InvestmentAccount
        setAccounts((current) => [...current, saved])
        setAccountId(String(saved.id))
      }
      setDialog(null)
      refocus(dialog.kind)
    } catch {
      setDialogError(OFFLINE)
    } finally {
      setDialogPending(false)
    }
  }

  return {
    ...saving,
    check,
    portfolios,
    accounts,
    portfolioId,
    setPortfolioId,
    accountId,
    setAccountId,
    setPlace,
    resetPlace,
    /** With a single portfolio the choice is implicit: no field for it. */
    hasPortfolioChoice: portfolios.length !== 1,
    portfolioRef,
    accountRef,
    dialog,
    dialogPending,
    dialogError,
    openDialog,
    closeDialog,
    saveRelated,
  }
}

export type MovementForm = ReturnType<typeof useMovementForm<unknown>>

/** A date left incomplete takes away what depended on the previous day
 * (a hint, what was available), after the same pause the date's own error
 * waits for; a date typed keeps them until the new day's arrive. */
export function useDateCleared(day: string, cleanup: () => void) {
  const latest = useRef(cleanup)
  useEffect(() => {
    latest.current = cleanup
  })
  useEffect(() => {
    if (day) return
    const timer = window.setTimeout(() => latest.current(), DATE_FEEDBACK_DELAY)
    return () => window.clearTimeout(timer)
  }, [day])
}
