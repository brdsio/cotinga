"use client"

/**
 * What every investment's details page shares, whatever its class: the
 * breadcrumb it publishes, the API address of its scope, the names of its
 * portfolios and platforms, and deleting one of its operations (the
 * confirmation dialog included). Each class keeps its own data, tables and
 * texts; ``bank-securities/details-view.tsx`` is the shortest example.
 */

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ComponentProps,
} from "react"
import { useRouter } from "next/navigation"

import { useInvestmentNavigation } from "@/components/shell/investment-navigation"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import type { PortfolioOverview } from "@/lib/api"
import { apiErrorMessage } from "@/lib/api-error"
import { detailPath, type ApiSegment } from "@/lib/asset-routes"
import { apiResult } from "@/lib/client"
import { movementActionsFocus } from "@/lib/investments/action-names"
import {
  closedPositionsHref,
  portfolioTrail,
  walletQuery,
  type ClosedSort,
} from "@/lib/investments/context"
import { focusWhenEnabled } from "@/lib/shared/field-errors"
import { notifyMovementsChanged } from "@/lib/investments/movements-events"
import type { PositionSort } from "@/lib/investments/position-summary"

/** The scope a details page was opened in: a portfolio, a platform, both or neither. */
export type DetailScope = {
  instrument_id: number
  portfolio_id?: number | null
  investment_account_id?: number | null
}

/** The page's data in its scope: `/api/<segment>/<id>?portfolio_id=…`. */
export function detailEndpoint(segment: ApiSegment, initial: DetailScope) {
  const query = new URLSearchParams()
  if (initial.portfolio_id)
    query.set("portfolio_id", String(initial.portfolio_id))
  if (initial.investment_account_id)
    query.set("investment_account_id", String(initial.investment_account_id))
  return `/api/${segment}/${initial.instrument_id}${query.size ? `?${query}` : ""}`
}

/** The investments list the page was opened from, with its portfolio and sort. */
export const walletHref = (initial: DetailScope, sort: PositionSort) =>
  `/investments?${walletQuery(initial.portfolio_id ?? undefined, sort)}`

/** "BTG Pactual · Conta 2", "Pessoal": how the header and tables name a scope. */
export function scopeNames(overview: PortfolioOverview) {
  return {
    accountName(id: number) {
      const account = overview.accounts.find((item) => item.id === id)
      return account
        ? [
            account.institution?.name ?? "Instituição não informada",
            account.nickname,
          ]
            .filter(Boolean)
            .join(" · ")
        : "Plataforma não disponível"
    },
    portfolioName(id: number) {
      return (
        overview.portfolios.find((item) => item.id === id)?.name ??
        "Portfólio não disponível"
      )
    },
  }
}

/** The portfolio and platform a new operation goes to: the page's scope,
 *  else the only one its operations have. */
export function operationScope(
  initial: DetailScope,
  movements: { portfolio_id: number; investment_account_id: number }[]
) {
  const unique = (values: number[]) =>
    new Set(values).size === 1 ? values[0] : undefined
  return {
    portfolioId:
      initial.portfolio_id ?? unique(movements.map((m) => m.portfolio_id)),
    accountId:
      initial.investment_account_id ??
      unique(movements.map((m) => m.investment_account_id)),
  }
}

/**
 * Publishes the page's breadcrumb (Investimentos > portfolio > Encerrados >
 * name) and the list the menu marks, as long as the page is open.
 */
export function useInvestmentCrumbs({
  initial,
  name,
  closed,
  overview,
  sort,
  closedSort,
}: {
  initial: DetailScope
  name: string
  // Sold out in this scope: the investment sits under "Encerrados".
  closed: boolean
  overview: PortfolioOverview
  sort: PositionSort
  closedSort: ClosedSort
}) {
  const { setInvestment, setScope } = useInvestmentNavigation()
  const portfolios = overview.portfolios
  const scopedPortfolioId = initial.portfolio_id ?? undefined
  const backHref = walletHref(initial, sort)
  const path = detailPath(initial.instrument_id)
  useEffect(() => {
    const portfolioCrumb = portfolioTrail(
      portfolios,
      scopedPortfolioId,
      backHref
    )
    setInvestment({
      path,
      ticker: name,
      // With a portfolio crumb, "Investimentos" is the consolidated view.
      walletHref: portfolioCrumb.length
        ? `/investments?${walletQuery(undefined, sort)}`
        : backHref,
      trail: closed
        ? [
            ...portfolioCrumb,
            {
              name: "Encerrados",
              href: closedPositionsHref(scopedPortfolioId, closedSort),
            },
          ]
        : portfolioCrumb,
    })
    setScope({
      portfolioId: scopedPortfolioId,
      section: closed ? "closed" : "open",
    })
    return () => setInvestment(null)
  }, [
    backHref,
    closed,
    closedSort,
    name,
    path,
    portfolios,
    scopedPortfolioId,
    setInvestment,
    setScope,
    sort,
  ])
  return backHref
}

/**
 * Where focus returns when a form or a confirmation closes: the menu of the
 * operation it came from, or "Registrar" when it came from there or the row
 * is gone.
 */
export function useOperationFocus() {
  const registerRef = useRef<HTMLButtonElement>(null)
  const last = useRef<number | null>(null)
  const openedFrom = useCallback((id: number | null) => {
    last.current = id
  }, [])
  const finalFocus = useCallback(
    () => movementActionsFocus(last.current, registerRef.current),
    []
  )
  return { registerRef, openedFrom, finalFocus }
}

type Deletable = { id: number; version: number }

/**
 * Deleting an operation: the one asked about, the request, and what follows.
 * With the last operation gone the investment left the wallet, and so does
 * the page; otherwise it reloads.
 */
export function useMovementDeletion<T extends Deletable>({
  url,
  endpoint,
  backHref,
  reload,
  isEmpty,
  onDeleted,
  failure = "Não foi possível excluir esta operação. Tente novamente.",
}: {
  // The DELETE address of an operation (`/api/bank-securities/movements/12`).
  url: (movement: T) => string
  // The page's data, to tell whether anything is left.
  endpoint: string
  backHref: string
  reload: () => Promise<void>
  isEmpty: (body: unknown) => boolean
  // Before the confirmation closes: the row is about to go.
  onDeleted?: () => void
  failure?: string
}) {
  const router = useRouter()
  const [deleting, setDeleting] = useState<T | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)
  const ask = useCallback((movement: T) => {
    setError(null)
    setDeleting(movement)
  }, [])
  const cancel = useCallback(() => {
    if (!pending) setDeleting(null)
  }, [pending])
  async function nothingLeft() {
    try {
      const response = await apiResult(endpoint)
      if (response.status === 404) return true
      if (!response.ok) return false
      return isEmpty(response.body)
    } catch {
      return false
    }
  }
  /** Refused: the dialog stays, and the button that had the focus was
   * disabled meanwhile. It goes back to the safe choice. */
  function refuse(message: string) {
    setError(message)
    focusWhenEnabled(() => cancelRef.current)
  }
  async function remove() {
    if (!deleting || pending) return
    setPending(true)
    setError(null)
    try {
      const response = await apiResult(url(deleting), {
        method: "DELETE",
        body: { version: deleting.version },
      })
      if (!response.ok) {
        refuse(apiErrorMessage(response.body, failure))
        return
      }
      onDeleted?.()
      setDeleting(null)
      notifyMovementsChanged()
      if (await nothingLeft()) {
        router.replace(backHref)
        return
      }
      await reload()
    } catch {
      refuse(
        "Não foi possível confirmar a exclusão. Recarregue o histórico antes de tentar novamente."
      )
    } finally {
      setPending(false)
    }
  }
  return { deleting, pending, error, cancelRef, ask, cancel, remove }
}

export type MovementDeletion<T extends Deletable> = ReturnType<
  typeof useMovementDeletion<T>
>

/** The confirmation: an alert dialog, focus on "Cancelar", the action on its button. */
export function DeleteMovementDialog<T extends Deletable>({
  deletion,
  title,
  description,
  confirm,
  finalFocus,
}: {
  deletion: MovementDeletion<T>
  title: string
  // What goes and what is recalculated.
  description: string
  // "Excluir operação", "Excluir cupom".
  confirm: string
  // Where focus goes back when it closes (the action that opened it).
  finalFocus: ComponentProps<typeof DialogContent>["finalFocus"]
}) {
  const { deleting, pending, error, cancelRef, cancel, remove } = deletion
  return (
    <Dialog
      open={deleting !== null}
      onOpenChange={(open) => {
        if (!open) cancel()
      }}
    >
      <DialogContent
        role="alertdialog"
        initialFocus={cancelRef}
        finalFocus={finalFocus}
        showCloseButton={false}
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{deleting ? description : ""}</DialogDescription>
        </DialogHeader>
        {error ? (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        ) : null}
        <DialogFooter>
          <Button
            ref={cancelRef}
            variant="outline"
            disabled={pending}
            onClick={cancel}
          >
            Cancelar
          </Button>
          <Button
            variant="destructive"
            disabled={pending}
            onClick={() => void remove()}
          >
            {pending ? "Excluindo…" : confirm}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
