"use client"

import { FormEvent, useRef, useState } from "react"
import { useRouter } from "next/navigation"
import { MoreHorizontal, Plus } from "lucide-react"

import { Button } from "@/components/ui/button"
import { PageHeader } from "@/components/shared/page-header"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import type { PortfolioItem } from "@/lib/api"
import { apiErrorMessage } from "@/lib/api-error"
import { apiResult } from "@/lib/client"
import { focusField } from "@/lib/shared/field-errors"

type DialogMode =
  { type: "create" } | { type: "rename"; item: PortfolioItem } | null

export function PortfolioManager({ initial }: { initial: PortfolioItem[] }) {
  const router = useRouter()
  const [items, setItems] = useState(initial)
  const [dialog, setDialog] = useState<DialogMode>(null)
  const [name, setName] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  // Said once the dialog closes: the table changes without a word.
  const [done, setDone] = useState("")
  const inputRef = useRef<HTMLInputElement>(null)
  const newButtonRef = useRef<HTMLButtonElement>(null)
  const actionButtonRefs = useRef(new Map<number, HTMLButtonElement>())

  const originalName = dialog?.type === "rename" ? dialog.item.name : ""
  const validName = Boolean(name.trim())
  const canSubmit =
    validName && (dialog?.type === "create" || name.trim() !== originalName)
  function openCreate() {
    setName("")
    setError(null)
    setDialog({ type: "create" })
  }

  function openRename(item: PortfolioItem) {
    setName(item.name)
    setError(null)
    setDialog({ type: "rename", item })
  }

  function closeDialog() {
    if (pending) return
    setDialog(null)
    setName("")
    setError(null)
  }

  function getFinalFocus() {
    if (dialog?.type === "rename") {
      return actionButtonRefs.current.get(dialog.item.id) ?? null
    }
    return newButtonRef.current
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending || !dialog || !canSubmit) return
    const cleanedName = name.trim()
    const creating = dialog.type === "create"
    const path = creating
      ? "/api/portfolios"
      : `/api/portfolios/${dialog.item.id}`
    setError(null)
    setPending(true)
    try {
      const response = await apiResult(path, {
        method: creating ? "POST" : "PATCH",
        body: { name: cleanedName },
      })
      if (!response.ok) {
        setError(
          apiErrorMessage(
            response.body,
            `Não foi possível ${creating ? "criar" : "renomear"} o portfólio.`
          )
        )
        focusField("portfolio-name")
        return
      }
      const saved = response.body as PortfolioItem
      setDone(`Portfólio ${saved.name} ${creating ? "criado" : "renomeado"}.`)
      setItems((current) =>
        creating
          ? [...current, saved]
          : current.map((item) => (item.id === saved.id ? saved : item))
      )
      setDialog(null)
      setName("")
      router.refresh()
    } catch {
      setError("Não foi possível conectar ao Cotinga.")
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="grid min-w-0 gap-8">
      <PageHeader
        title="Portfólios"
        description="Organize seus investimentos em grupos com o significado que preferir."
        actions={
          <Button ref={newButtonRef} type="button" onClick={openCreate}>
            <Plus />
            Novo portfólio
          </Button>
        }
      />

      <p role="status" className="sr-only">
        {done}
      </p>
      <Table>
        <TableCaption className="sr-only">Portfólios cadastrados</TableCaption>
        <TableHeader>
          <TableRow>
            <TableHead scope="col">Portfólio</TableHead>
            <TableHead scope="col" className="w-12 text-right">
              <span className="sr-only">Ações</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow key={item.id}>
              <TableHead scope="row" className="h-auto py-2 whitespace-normal">
                {item.name}
              </TableHead>
              <TableCell className="text-right">
                <DropdownMenu>
                  <DropdownMenuTrigger
                    render={
                      <Button
                        ref={(node) => {
                          if (node) actionButtonRefs.current.set(item.id, node)
                          else actionButtonRefs.current.delete(item.id)
                        }}
                        variant="ghost"
                        size="icon"
                        aria-label={`Ações de ${item.name}`}
                      />
                    }
                  >
                    <MoreHorizontal />
                  </DropdownMenuTrigger>
                  <DropdownMenuContent
                    align="end"
                    className="w-max min-w-48 [&_[role=menuitem]]:whitespace-nowrap"
                  >
                    <DropdownMenuItem
                      aria-label={`Renomear portfólio ${item.name}`}
                      onClick={() => openRename(item)}
                    >
                      Renomear portfólio
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </TableCell>
            </TableRow>
          ))}
          {items.length === 0 ? (
            <TableRow>
              <TableCell
                colSpan={2}
                className="h-24 text-center text-muted-foreground"
              >
                Nenhum portfólio cadastrado.
              </TableCell>
            </TableRow>
          ) : null}
        </TableBody>
      </Table>

      <Dialog
        open={dialog !== null}
        onOpenChange={(open) => {
          if (!open) closeDialog()
        }}
      >
        <DialogContent initialFocus={inputRef} finalFocus={getFinalFocus}>
          <form className="grid gap-4" onSubmit={submit}>
            <DialogHeader>
              <DialogTitle>
                {dialog?.type === "rename"
                  ? "Renomear portfólio"
                  : "Novo portfólio"}
              </DialogTitle>
              <DialogDescription>
                {dialog?.type === "rename"
                  ? "Altere o nome sem modificar o histórico do portfólio."
                  : "Escolha um nome para organizar seus investimentos."}
              </DialogDescription>
            </DialogHeader>
            <div className="grid gap-2">
              <Label htmlFor="portfolio-name">Nome do portfólio</Label>
              <Input
                ref={inputRef}
                id="portfolio-name"
                name="name"
                value={name}
                maxLength={120}
                placeholder="Ex.: Longo prazo"
                required
                aria-invalid={Boolean(error)}
                aria-describedby={error ? "portfolio-error" : undefined}
                onChange={(event) => {
                  setName(event.target.value)
                  setError(null)
                }}
              />
              {error ? (
                <p
                  id="portfolio-error"
                  role="alert"
                  className="text-sm text-destructive"
                >
                  {error}
                </p>
              ) : null}
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={pending}
                onClick={closeDialog}
              >
                Cancelar
              </Button>
              <Button type="submit" disabled={pending || !canSubmit}>
                {pending
                  ? dialog?.type === "rename"
                    ? "Salvando…"
                    : "Criando…"
                  : dialog?.type === "rename"
                    ? "Salvar"
                    : "Criar"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
