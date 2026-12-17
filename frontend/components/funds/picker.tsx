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
import type { FundProduct, FundSearchItem } from "@/lib/api"
import { api } from "@/lib/client"

/** The fund as the form needs it: a search result or the fund of the page. */
export type PickedFund = Pick<
  FundSearchItem,
  "key" | "name" | "cnpj" | "come_cotas"
> &
  Partial<FundSearchItem>

/** Lower case without accents, single spaces: as the server's search. */
const plain = (text: string) =>
  text
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(" ")

function details(item: PickedFund) {
  return [
    item.cnpj,
    item.classification,
    item.status && !item.active ? item.status : null,
  ]
    .filter(Boolean)
    .join(" · ")
}

/**
 * CVM's registry, searched by name or CNPJ. A fund form never lists pension
 * funds and a pension form lists only them: the server filters by `product`.
 * `held` (a redemption): only the funds held, listed as soon as it opens.
 */
export function FundPicker({
  id,
  product,
  value,
  onChange,
  error,
  buttonRef,
  locked = false,
  held = false,
}: {
  id: string
  product: FundProduct
  value: PickedFund | null
  onChange: (fund: FundSearchItem) => void
  error?: string | null
  buttonRef?: RefObject<HTMLButtonElement | null>
  /** The fund of the page: shown, not chosen. */
  locked?: boolean
  /** Only the funds the investor holds quotas of. */
  held?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [items, setItems] = useState<FundSearchItem[]>([])
  const [state, setState] = useState<
    "idle" | "loading" | "ready" | "unavailable" | "failed"
  >("idle")
  const search = query.trim()
  // The funds held are few: asked for once, as soon as the redemption is
  // chosen (ready when the list opens), and narrowed here as one types.
  const [heldItems, setHeldItems] = useState<FundSearchItem[] | null>(null)
  const [heldFailed, setHeldFailed] = useState(false)
  useEffect(() => {
    if (!held || locked) return
    const controller = new AbortController()
    void (async () => {
      try {
        const result = await api<{ items: FundSearchItem[] }>(
          `/api/funds/search?product=${product}&held=true`,
          { signal: controller.signal }
        )
        if (controller.signal.aborted) return
        setHeldItems(result.items)
        setHeldFailed(false)
      } catch {
        if (!controller.signal.aborted) setHeldFailed(true)
      }
    })()
    return () => controller.abort()
  }, [held, locked, product])
  const searching = !held && search.length >= 2
  useEffect(() => {
    if (!searching) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      setState("loading")
      try {
        const result = await api<{
          ready: boolean
          items: FundSearchItem[]
        }>(
          `/api/funds/search?product=${product}&q=${encodeURIComponent(search)}`,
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
  }, [search, product, searching])
  const wanted = plain(search)
  const numbers = search.replace(/\D/g, "")
  const shown = held
    ? (heldItems ?? []).filter(
        (item) =>
          !wanted ||
          plain(
            `${item.name} ${item.full_name} ${item.fund_name ?? ""}`
          ).includes(wanted) ||
          (!!numbers && item.cnpj.replace(/\D/g, "").includes(numbers))
      )
    : searching
      ? items
      : []
  const empty = held
    ? heldFailed
      ? "Não foi possível buscar os fundos. Tente de novo."
      : heldItems == null
        ? "Buscando…"
        : heldItems.length === 0
          ? product === "pension"
            ? "Nenhum plano de previdência com cotas para resgatar."
            : "Nenhum fundo com cotas para resgatar."
          : product === "pension"
            ? "Nenhum plano em carteira com este nome ou CNPJ."
            : "Nenhum fundo em carteira com este nome ou CNPJ."
    : !searching
      ? "Digite o nome ou o CNPJ do fundo."
      : state === "loading"
        ? "Buscando…"
        : state === "unavailable"
          ? "O cadastro de fundos da CVM ainda está sendo baixado. Tente de novo em instantes."
          : state === "failed"
            ? "Não foi possível buscar os fundos. Tente de novo."
            : product === "pension"
              ? "Nenhum fundo de previdência encontrado."
              : "Nenhum fundo encontrado."
  const label = product === "pension" ? "Fundo do plano" : "Fundo"
  if (locked && value) {
    return (
      <div className="grid gap-2 sm:col-span-2">
        <span className="text-sm leading-none font-medium">{label}</span>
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
      <Label htmlFor={id}>{label}</Label>
      <Combobox
        items={shown}
        value={value as FundSearchItem | null}
        onValueChange={(item: FundSearchItem | null) => {
          if (item) onChange(item)
        }}
        itemToStringLabel={(item: FundSearchItem) => item.name}
        isItemEqualToValue={(item: FundSearchItem, current: FundSearchItem) =>
          item.key === current.key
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
            {(item: PickedFund | null) =>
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
                    ? "Escolha um fundo em carteira"
                    : "Busque pelo nome ou CNPJ"}
                </span>
              )
            }
          </ComboboxValue>
        </ComboboxTrigger>
        <ComboboxContent className="min-w-(--anchor-width)">
          <ComboboxInput
            showTrigger={false}
            aria-label={`Buscar ${label.toLocaleLowerCase("pt-BR")}`}
            placeholder="Nome ou CNPJ do fundo"
          />
          <ComboboxEmpty>{empty}</ComboboxEmpty>
          <ComboboxList>
            {(item: FundSearchItem) => (
              <ComboboxItem key={item.key} value={item}>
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
