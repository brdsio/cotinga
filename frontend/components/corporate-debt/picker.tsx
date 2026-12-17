"use client"

import { useEffect, useState } from "react"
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
import type { CorporateKind, CorporateSearchItem } from "@/lib/api"
import { historyDate } from "@/lib/investments/history"
import { api } from "@/lib/client"

/** The title as the form needs it: a search result or the page's. */
export type PickedTitle = Pick<CorporateSearchItem, "code" | "name"> &
  Partial<CorporateSearchItem>

/** Lower case without accents, single spaces. */
const plain = (text: string) =>
  text
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(" ")

export function titleDetails(item: PickedTitle) {
  return [
    item.rate_label,
    item.maturity ? `vence em ${historyDate(item.maturity)}` : null,
    item.exempt ? "isento de IR" : null,
    item.situation && !["Registrado", "Adimplente"].includes(item.situation)
      ? item.situation
      : null,
  ]
    .filter(Boolean)
    .join(" · ")
}

/**
 * Debentures of the SND (code, issuer or ISIN), or CRI and CRA of CVM's
 * reports (CETIP code, ISIN or securitizer). `held` (a sale): only the titles
 * held, listed as soon as it opens.
 */
export function CorporatePicker({
  id,
  kind,
  value,
  onChange,
  error,
  locked = false,
  held = false,
}: {
  id: string
  kind: CorporateKind
  value: PickedTitle | null
  onChange: (title: CorporateSearchItem) => void
  error?: string | null
  locked?: boolean
  held?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [items, setItems] = useState<CorporateSearchItem[]>([])
  const [state, setState] = useState<
    "idle" | "loading" | "ready" | "unavailable" | "failed"
  >("idle")
  const search = query.trim()
  // The titles held are few: asked for once, as soon as the sale is chosen
  // (ready when the list opens), and narrowed here as one types. Kept apart
  // from the registry search, so a list opened on a purchase never shows in
  // a sale.
  const [heldItems, setHeldItems] = useState<CorporateSearchItem[] | null>(null)
  const [heldFailed, setHeldFailed] = useState(false)
  useEffect(() => {
    if (!held || locked) return
    const controller = new AbortController()
    void (async () => {
      try {
        const result = await api<{
          items: CorporateSearchItem[]
        }>(`/api/corporate-debt/search?kind=${kind}&held=true`, {
          signal: controller.signal,
        })
        if (controller.signal.aborted) return
        setHeldItems(result.items)
        setHeldFailed(false)
      } catch {
        if (!controller.signal.aborted) setHeldFailed(true)
      }
    })()
    return () => controller.abort()
  }, [held, locked, kind])
  const searching = !held && open && search.length >= 2
  useEffect(() => {
    if (!searching) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      setState("loading")
      try {
        const result = await api<{
          ready: boolean
          items: CorporateSearchItem[]
        }>(
          `/api/corporate-debt/search?kind=${kind}&q=${encodeURIComponent(search)}`,
          { signal: controller.signal }
        )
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
  }, [search, searching, kind])
  // Code, name, issuer or ISIN, without accents.
  const wanted = plain(search)
  const shown = held
    ? (heldItems ?? []).filter(
        (item) =>
          !wanted ||
          plain(
            `${item.code} ${item.name} ${item.issuer} ${item.isin ?? ""}`
          ).includes(wanted)
      )
    : searching
      ? items
      : []
  const label = kind === "debenture" ? "Debênture" : "CRI ou CRA"
  const empty = held
    ? heldFailed
      ? "Não foi possível buscar. Tente de novo."
      : heldItems == null
        ? "Buscando…"
        : heldItems.length === 0
          ? "Nenhum título em carteira para vender."
          : "Nenhum título em carteira com este código ou nome."
    : search.length < 2
      ? kind === "debenture"
        ? "Digite o código, o emissor ou o ISIN."
        : "Digite o código CETIP, o ISIN ou a securitizadora."
      : state === "loading"
        ? "Buscando…"
        : state === "unavailable"
          ? kind === "debenture"
            ? "O cadastro de debêntures ainda está sendo baixado. Tente de novo em instantes."
            : "O cadastro de CRI e CRA ainda está sendo baixado. Tente de novo em instantes."
          : state === "failed"
            ? "Não foi possível buscar. Tente de novo."
            : "Nenhum título encontrado."
  if (locked && value) {
    return (
      <div className="grid gap-2 sm:col-span-2">
        <span className="text-sm leading-none font-medium">{label}</span>
        <p className="grid min-w-0">
          <span className="truncate">{value.name}</span>
          <span className="truncate text-sm text-muted-foreground">
            {titleDetails(value)}
          </span>
        </p>
      </div>
    )
  }
  return (
    <div className="grid gap-2 sm:col-span-2">
      <Label htmlFor={id}>{label}</Label>
      <Combobox
        items={shown}
        value={value as CorporateSearchItem | null}
        onValueChange={(item: CorporateSearchItem | null) => {
          if (item) onChange(item)
        }}
        itemToStringLabel={(item: CorporateSearchItem) => item.name}
        isItemEqualToValue={(
          item: CorporateSearchItem,
          current: CorporateSearchItem
        ) => item.code === current.code}
        filter={null}
        inputValue={query}
        onInputValueChange={setQuery}
        open={open}
        onOpenChange={setOpen}
      >
        <ComboboxTrigger
          render={
            <Button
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
            {(item: PickedTitle | null) =>
              item ? (
                <span className="grid min-w-0">
                  <span className="truncate">{item.name}</span>
                  <span className="truncate text-sm text-muted-foreground">
                    {titleDetails(item)}
                  </span>
                </span>
              ) : (
                <span className="text-muted-foreground">
                  {held
                    ? "Escolha um título em carteira"
                    : kind === "debenture"
                      ? "Busque pelo código ou emissor"
                      : "Busque pelo código CETIP ou securitizadora"}
                </span>
              )
            }
          </ComboboxValue>
        </ComboboxTrigger>
        <ComboboxContent className="min-w-(--anchor-width)">
          <ComboboxInput
            showTrigger={false}
            aria-label="Buscar título"
            placeholder={
              kind === "debenture"
                ? "Código, emissor ou ISIN (IPIPA6, Petrobras)"
                : "Código CETIP, ISIN ou securitizadora"
            }
          />
          <ComboboxEmpty>{empty}</ComboboxEmpty>
          <ComboboxList>
            {(item: CorporateSearchItem) => (
              <ComboboxItem key={item.code} value={item}>
                <span className="grid min-w-0 flex-1">
                  <span className="truncate">{item.name}</span>
                  <span className="truncate text-sm text-muted-foreground">
                    {titleDetails(item)}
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
