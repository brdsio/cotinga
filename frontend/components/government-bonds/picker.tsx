"use client"

import { RefObject, useEffect, useState } from "react"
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
import { Label } from "@/components/ui/label"
import type { BondSearchItem } from "@/lib/api"
import { historyDate } from "@/lib/investments/history"
import { api } from "@/lib/client"

/** The bond as the form needs it: a search result or the bond of the page. */
export type PickedBond = Pick<BondSearchItem, "code" | "name"> &
  Partial<BondSearchItem>

/** Lower case without accents, single spaces: as the server's search. */
const plain = (text: string) =>
  text
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(" ")

function details(item: PickedBond) {
  return [
    item.maturity ? `Vence em ${historyDate(item.maturity)}` : null,
    item.coupons
      ? "Juros semestrais"
      : item.installments
        ? // The name has the year the income starts, not the maturity's.
          item.income_year && item.maturity
          ? `Renda mensal de ${item.income_year} a ${item.maturity.slice(0, 4)}`
          : "Renda mensal"
        : null,
    item.active === false && item.last_day
      ? `Negociado até ${historyDate(item.last_day)}`
      : null,
  ]
    .filter(Boolean)
    .join(" · ")
}

/**
 * Tesouro Direto's bonds, searched by name, year or code ("ipca 2035",
 * "ntn-b"), those still offered first. `held` (a sale): only the bonds held,
 * listed as soon as it opens.
 */
export function BondPicker({
  id,
  value,
  onChange,
  error,
  buttonRef,
  locked = false,
  held = false,
}: {
  id: string
  value: PickedBond | null
  onChange: (bond: BondSearchItem) => void
  error?: string | null
  buttonRef?: RefObject<HTMLButtonElement | null>
  /** The bond of the page: shown, not chosen. */
  locked?: boolean
  /** Only the bonds the investor holds. */
  held?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [items, setItems] = useState<BondSearchItem[]>([])
  const [state, setState] = useState<
    "idle" | "loading" | "ready" | "unavailable" | "failed"
  >("idle")
  const search = query.trim()
  // The bonds held are few: asked for once, as soon as the sale is chosen
  // (ready when the list opens), and narrowed here as one types. Kept apart
  // from the catalog, so a list opened on a purchase never shows in a sale.
  const [heldItems, setHeldItems] = useState<BondSearchItem[] | null>(null)
  const [heldFailed, setHeldFailed] = useState(false)
  useEffect(() => {
    if (!held || locked) return
    const controller = new AbortController()
    void (async () => {
      try {
        const result = await api<{ items: BondSearchItem[] }>(
          "/api/government-bonds/search?held=true",
          {
            signal: controller.signal,
          }
        )
        if (controller.signal.aborted) return
        setHeldItems(result.items)
        setHeldFailed(false)
      } catch {
        if (!controller.signal.aborted) setHeldFailed(true)
      }
    })()
    return () => controller.abort()
  }, [held, locked])
  // The catalog is small: it lists as soon as it opens.
  const searching = !held && open
  useEffect(() => {
    if (!searching) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      setState("loading")
      try {
        const result = await api<{
          ready: boolean
          items: BondSearchItem[]
        }>(`/api/government-bonds/search?q=${encodeURIComponent(search)}`, {
          signal: controller.signal,
        })
        if (controller.signal.aborted) return
        setItems(result.items)
        setState(result.ready ? "ready" : "unavailable")
      } catch {
        if (!controller.signal.aborted) setState("failed")
      }
    }, 250)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [search, searching])
  // As the server's search of the bonds held: every word in the name or
  // the maturity, without accents ("ipca 2035", "ipca+").
  const words = plain(search).replace(/\+/g, " ").split(" ").filter(Boolean)
  const shown = held
    ? (heldItems ?? []).filter((item) => {
        const text = plain(
          `${item.name} ${item.maturity ? historyDate(item.maturity) : ""}`
        ).replace(/\+/g, " ")
        return words.every((word) => text.includes(word))
      })
    : searching
      ? items
      : []
  const empty = held
    ? heldFailed
      ? "Não foi possível buscar os títulos. Tente de novo."
      : heldItems == null
        ? "Buscando…"
        : heldItems.length === 0
          ? "Nenhum título em carteira para vender."
          : "Nenhum título em carteira com este nome."
    : state === "loading"
      ? "Buscando…"
      : state === "unavailable"
        ? "Os preços do Tesouro Direto ainda estão sendo baixados. Tente de novo em instantes."
        : state === "failed"
          ? "Não foi possível buscar os títulos. Tente de novo."
          : "Nenhum título encontrado."
  if (locked && value) {
    return (
      <div className="grid gap-2 sm:col-span-2">
        <span className="text-sm leading-none font-medium">Título</span>
        <p className="grid min-w-0">
          <span className="truncate">{value.name}</span>
          <span className="truncate text-sm text-muted-foreground">
            {details(value)}
          </span>
        </p>
      </div>
    )
  }
  return (
    <div className="grid gap-2 sm:col-span-2">
      <Label htmlFor={id}>Título</Label>
      <Combobox
        items={shown}
        value={value as BondSearchItem | null}
        onValueChange={(item: BondSearchItem | null) => {
          if (item) onChange(item)
        }}
        itemToStringLabel={(item: BondSearchItem) => item.name}
        isItemEqualToValue={(item: BondSearchItem, current: BondSearchItem) =>
          item.code === current.code
        }
        filter={null}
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
              aria-invalid={!!error}
              aria-describedby={error ? `${id}-error` : undefined}
              className="h-auto min-h-9 w-full justify-between py-1.5 text-left font-normal"
            />
          }
        >
          <ComboboxValue>
            {(item: PickedBond | null) =>
              item ? (
                <span className="grid min-w-0">
                  <span className="truncate">{item.name}</span>
                  <span className="truncate text-sm text-muted-foreground">
                    {details(item)}
                  </span>
                </span>
              ) : (
                <span className="text-muted-foreground">
                  {held
                    ? "Escolha um título em carteira"
                    : "Busque pelo nome ou vencimento"}
                </span>
              )
            }
          </ComboboxValue>
        </ComboboxTrigger>
        <ComboboxContent className="min-w-(--anchor-width)">
          <ComboboxInput
            showTrigger={false}
            aria-label="Buscar título"
            placeholder="Nome, vencimento ou código (IPCA 2035, NTN-B)"
          />
          <ComboboxEmpty>{empty}</ComboboxEmpty>
          <ComboboxList>
            {(item: BondSearchItem) => (
              <ComboboxItem key={item.code} value={item}>
                <span className="grid min-w-0 flex-1">
                  <span className="truncate">{item.name}</span>
                  <span className="truncate text-sm text-muted-foreground">
                    {details(item)}
                  </span>
                </span>
              </ComboboxItem>
            )}
          </ComboboxList>
        </ComboboxContent>
      </Combobox>
      {error ? (
        <p id={`${id}-error`} className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
    </div>
  )
}
