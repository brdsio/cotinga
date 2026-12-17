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
import type { BankIssuer } from "@/lib/api"
import { api } from "@/lib/client"

/** The issuer as the form needs it: a search result or a title's issuer. */
export type PickedIssuer = Pick<BankIssuer, "cnpj" | "name"> &
  Partial<BankIssuer>

/** "33.264.668": the CNPJ's root, the part IF.data keys institutions by. */
export function cnpjRoot(cnpj: string) {
  const digits = cnpj.replace(/\D/g, "").padStart(8, "0").slice(0, 8)
  return `${digits.slice(0, 2)}.${digits.slice(2, 5)}.${digits.slice(5)}`
}

/** "CNPJ 33.264.668 · Banco Múltiplo · FGC", "· conglomerado Itaú Unibanco". */
export function issuerDetails(item: PickedIssuer) {
  const group =
    item.group && item.group !== item.cnpj && item.group_name
      ? item.group_name === item.name
        ? "líder do conglomerado"
        : `conglomerado ${item.group_name}`
      : null
  return [
    `CNPJ ${cnpjRoot(item.cnpj)}`,
    item.segment,
    group,
    item.guarantor,
    item.status && item.status !== "A" ? item.status_name : null,
  ]
    .filter(Boolean)
    .join(" · ")
}

/**
 * Institutions that issue CDB, RDB and the letters, from the last quarter of
 * Banco Central's registry (IF.data), by name or CNPJ.
 */
export function BankIssuerPicker({
  id,
  value,
  onChange,
  error,
  locked = false,
}: {
  id: string
  value: PickedIssuer | null
  onChange: (issuer: BankIssuer) => void
  error?: string | null
  /** The issuer of a title already registered: shown, not chosen. */
  locked?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [items, setItems] = useState<BankIssuer[]>([])
  const [state, setState] = useState<
    "idle" | "loading" | "ready" | "unavailable" | "failed"
  >("idle")
  const search = query.trim()
  useEffect(() => {
    if (!open || search.length < 2) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      setState("loading")
      try {
        const result = await api<{
          ready: boolean
          items: BankIssuer[]
        }>(
          `/api/bank-securities/issuers/search?q=${encodeURIComponent(search)}`,
          {
            signal: controller.signal,
          }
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
  }, [search, open])
  const shown = open && search.length >= 2 ? items : []
  const empty =
    search.length < 2
      ? "Digite o nome do banco ou o CNPJ."
      : state === "loading"
        ? "Buscando…"
        : state === "unavailable"
          ? "O cadastro de instituições do Banco Central ainda está sendo baixado. Tente de novo em instantes."
          : state === "failed"
            ? "Não foi possível buscar os emissores. Tente de novo."
            : "Nenhuma instituição encontrada."
  if (locked && value) {
    return (
      <div className="grid gap-2 sm:col-span-2">
        <span className="text-sm leading-none font-medium">Emissor</span>
        <p className="grid min-w-0">
          <span className="truncate">{value.name}</span>
          <span className="truncate text-sm text-muted-foreground">
            {issuerDetails(value)}
          </span>
        </p>
      </div>
    )
  }
  return (
    <div className="grid gap-2 sm:col-span-2">
      <Label htmlFor={id}>Emissor</Label>
      <Combobox
        items={shown}
        value={value as BankIssuer | null}
        onValueChange={(item: BankIssuer | null) => {
          if (item) onChange(item)
        }}
        itemToStringLabel={(item: BankIssuer) => item.name}
        isItemEqualToValue={(item: BankIssuer, current: BankIssuer) =>
          item.cnpj === current.cnpj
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
              id={id}
              type="button"
              variant="outline"
              aria-required="true"
              aria-invalid={!!error}
              aria-describedby={error ? `${id}-error ${id}-help` : `${id}-help`}
              className="h-auto min-h-9 w-full justify-between py-1.5 text-left font-normal"
            />
          }
        >
          <ComboboxValue>
            {(item: PickedIssuer | null) =>
              item ? (
                <span className="grid min-w-0">
                  <span className="truncate">{item.name}</span>
                  <span className="truncate text-sm text-muted-foreground">
                    {issuerDetails(item)}
                  </span>
                </span>
              ) : (
                <span className="text-muted-foreground">
                  Busque pelo nome ou CNPJ
                </span>
              )
            }
          </ComboboxValue>
        </ComboboxTrigger>
        <ComboboxContent className="min-w-(--anchor-width)">
          <ComboboxInput
            showTrigger={false}
            aria-label="Buscar emissor"
            placeholder="Nome ou CNPJ (Banco XP, 33.264.668)"
          />
          <ComboboxEmpty>{empty}</ComboboxEmpty>
          <ComboboxList>
            {(item: BankIssuer) => (
              <ComboboxItem key={item.cnpj} value={item}>
                <span className="grid min-w-0 flex-1">
                  <span className="truncate">{item.name}</span>
                  <span className="truncate text-sm text-muted-foreground">
                    {issuerDetails(item)}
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
      <p id={`${id}-help`} className="text-sm text-muted-foreground">
        Pelo cadastro do Banco Central, que diz o conglomerado de cada
        instituição para o limite do FGC.
      </p>
    </div>
  )
}
