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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { apiErrorMessage, validationMessage } from "@/lib/api-error"
import type { InvestmentAccount, PortfolioOverview } from "@/lib/api"
import { formatCnpj } from "@/lib/account/cnpj"
import { apiResult } from "@/lib/client"
import { distinctNames } from "@/lib/investments/action-names"
import { errorProps, focusField } from "@/lib/shared/field-errors"

type DialogMode =
  { type: "create" } | { type: "edit"; account: InvestmentAccount } | null
/** The account as its row's actions name it: two in the same institution
 *  are told apart by the nickname, or by their order. */
const accountName = (account: InvestmentAccount) =>
  [account.institution?.name ?? "plataforma", account.nickname]
    .filter(Boolean)
    .join(" · ")
const currencies = ["BRL", "USD", "EUR"]

export function InvestmentPlatformManager({
  initialAccounts,
  institutions,
}: {
  initialAccounts: InvestmentAccount[]
  institutions: PortfolioOverview["institutions"]
}) {
  const router = useRouter()
  const [accounts, setAccounts] = useState(initialAccounts)
  const [dialog, setDialog] = useState<DialogMode>(null)
  const [platformName, setPlatformName] = useState("")
  const [currency, setCurrency] = useState("BRL")
  const [nickname, setNickname] = useState("")
  const [taxId, setTaxId] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  // Said once the dialog closes: the table changes without a word.
  const [done, setDone] = useState("")
  const names = distinctNames(
    accounts.map((account) => ({ key: account.id, name: accountName(account) }))
  )
  const platformNameRef = useRef<HTMLInputElement>(null)
  const newButtonRef = useRef<HTMLButtonElement>(null)
  const actionButtonRefs = useRef(new Map<number, HTMLButtonElement>())

  const editing = dialog?.type === "edit" ? dialog.account : null
  // Catalog institutions carry their own CNPJ; only custom ones are editable.
  const catalogTaxId =
    editing?.institution && !editing.institution.is_custom
      ? editing.institution.name === platformName.trim()
      : false
  const taxDigits = taxId.replace(/\D/g, "")
  const changed = editing
    ? platformName.trim() !== (editing.institution?.name ?? "") ||
      currency !== editing.default_currency ||
      nickname.trim() !== (editing.nickname ?? "") ||
      taxDigits !== (editing.institution?.tax_id ?? "")
    : Boolean(platformName.trim())

  function openCreate() {
    setDialog({ type: "create" })
    setPlatformName("")
    setCurrency("BRL")
    setNickname("")
    setTaxId("")
    setError(null)
  }

  function openEdit(account: InvestmentAccount) {
    setDialog({ type: "edit", account })
    setPlatformName(account.institution?.name ?? "")
    setCurrency(account.default_currency)
    setNickname(account.nickname ?? "")
    setTaxId(formatCnpj(account.institution?.tax_id))
    setError(null)
  }

  function closeDialog() {
    if (pending) return
    setDialog(null)
    setError(null)
  }

  function finalFocus() {
    return editing
      ? (actionButtonRefs.current.get(editing.id) ?? null)
      : newButtonRef.current
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending || !dialog || !changed || platformName.trim().length < 2) return
    const creating = dialog.type === "create"
    setPending(true)
    setError(null)
    try {
      const response = await apiResult(
        creating ? "/api/accounts" : `/api/accounts/${dialog.account.id}`,
        {
          method: creating ? "POST" : "PATCH",
          body: {
            institution_name: platformName.trim(),
            default_currency: currency,
            nickname: nickname.trim() || null,
            ...(catalogTaxId ? {} : { institution_tax_id: taxDigits || null }),
          },
        }
      )
      if (!response.ok) {
        const payload = response.body as { detail?: unknown } | null
        const detail = payload?.detail
        setError(
          apiErrorMessage(
            payload,
            Array.isArray(detail) && typeof detail[0]?.msg === "string"
              ? validationMessage(detail[0].msg)
              : creating
                ? "Não foi possível adicionar a plataforma."
                : "Não foi possível salvar as alterações."
          )
        )
        focusField("platform-name")
        return
      }
      const saved = response.body as InvestmentAccount
      setDone(
        `Plataforma ${accountName(saved)} ${creating ? "adicionada" : "atualizada"}.`
      )
      setAccounts((current) =>
        creating
          ? [...current, saved]
          : current.map((account) =>
              account.id === saved.id ? saved : account
            )
      )
      setDialog(null)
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
        title="Plataformas de investimento"
        description="Gerencie os bancos e corretoras onde mantém seus investimentos."
        actions={
          <Button ref={newButtonRef} type="button" onClick={openCreate}>
            <Plus /> Adicionar plataforma
          </Button>
        }
      />

      <p role="status" className="sr-only">
        {done}
      </p>
      <Table>
        <TableCaption className="sr-only">
          Plataformas de investimento cadastradas
        </TableCaption>
        <TableHeader>
          <TableRow>
            <TableHead scope="col">Plataforma</TableHead>
            <TableHead scope="col">Apelido</TableHead>
            <TableHead scope="col">CNPJ</TableHead>
            <TableHead scope="col">Moeda padrão</TableHead>
            <TableHead scope="col" className="w-12 text-right">
              <span className="sr-only">Ações</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {accounts.map((account) => (
            <TableRow key={account.id}>
              <TableHead scope="row" className="h-auto py-2">
                {account.institution?.name ?? "Instituição pendente"}
              </TableHead>
              <TableCell className="text-muted-foreground">
                {account.nickname ?? "Sem apelido"}
              </TableCell>
              <TableCell className="text-muted-foreground tabular-nums">
                {account.institution?.tax_id
                  ? formatCnpj(account.institution.tax_id)
                  : "Não informado"}
              </TableCell>
              <TableCell>{account.default_currency}</TableCell>
              <TableCell className="text-right">
                <DropdownMenu>
                  <DropdownMenuTrigger
                    render={
                      <Button
                        ref={(node) => {
                          if (node)
                            actionButtonRefs.current.set(account.id, node)
                          else actionButtonRefs.current.delete(account.id)
                        }}
                        variant="ghost"
                        size="icon"
                        aria-label={`Ações de ${names.get(account.id)}`}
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
                      aria-label={`Editar plataforma ${names.get(account.id)}`}
                      onClick={() => openEdit(account)}
                    >
                      Editar plataforma
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </TableCell>
            </TableRow>
          ))}
          {accounts.length === 0 ? (
            <TableRow>
              <TableCell
                colSpan={5}
                className="h-24 text-center text-muted-foreground"
              >
                Nenhuma plataforma cadastrada.
              </TableCell>
            </TableRow>
          ) : null}
        </TableBody>
      </Table>

      <Dialog
        open={dialog !== null}
        onOpenChange={(open) => !open && closeDialog()}
      >
        <DialogContent
          className="sm:max-w-md"
          initialFocus={platformNameRef}
          finalFocus={finalFocus}
        >
          <form className="grid gap-4" onSubmit={submit}>
            <DialogHeader>
              <DialogTitle>
                {editing ? "Editar plataforma" : "Adicionar plataforma"}
              </DialogTitle>
              <DialogDescription>
                {editing
                  ? "Atualize o nome, a moeda e o apelido desta conta."
                  : "Informe o nome da plataforma e os dados da conta."}
              </DialogDescription>
            </DialogHeader>
            <div className="grid gap-2">
              <Label htmlFor="platform-name">Nome da plataforma</Label>
              <Input
                ref={platformNameRef}
                id="platform-name"
                name="institution_name"
                {...errorProps(!!error, "platform-error")}
                value={platformName}
                minLength={2}
                maxLength={160}
                placeholder="Ex.: BTG Pactual"
                list="platform-suggestions"
                autoComplete="off"
                required
                onChange={(event) => setPlatformName(event.target.value)}
              />
              <datalist id="platform-suggestions">
                {institutions.map((item) => (
                  <option key={item.id} value={item.name} />
                ))}
              </datalist>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="platform-tax-id">CNPJ da corretora</Label>
              <Input
                id="platform-tax-id"
                name="institution_tax_id"
                value={
                  catalogTaxId
                    ? formatCnpj(editing?.institution?.tax_id)
                    : taxId
                }
                disabled={catalogTaxId}
                inputMode="numeric"
                maxLength={18}
                placeholder="00.000.000/0000-00"
                aria-describedby="platform-tax-id-help"
                onChange={(event) => setTaxId(event.target.value)}
                onBlur={() => setTaxId(formatCnpj(taxId))}
              />
              <p
                id="platform-tax-id-help"
                className="text-sm text-muted-foreground"
              >
                {catalogTaxId
                  ? "Definido pelo catálogo do Cotinga."
                  : "Opcional. É o CNPJ impresso na nota de corretagem; com ele, a importação reconhece a corretora."}
              </p>
            </div>
            <div className="grid gap-4 sm:grid-cols-[8rem_1fr]">
              <div className="grid gap-2">
                <Label htmlFor="platform-currency">Moeda</Label>
                <Select
                  name="default_currency"
                  value={currency}
                  items={currencies.map((value) => ({ value, label: value }))}
                  onValueChange={(value) => value && setCurrency(value)}
                >
                  <SelectTrigger id="platform-currency" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {currencies.map((value) => (
                      <SelectItem key={value} value={value}>
                        {value}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="grid gap-2">
                <Label htmlFor="platform-nickname">Apelido opcional</Label>
                <Input
                  id="platform-nickname"
                  name="nickname"
                  value={nickname}
                  maxLength={120}
                  placeholder="Ex.: Conta principal"
                  onChange={(event) => setNickname(event.target.value)}
                />
              </div>
            </div>
            {error ? (
              <p
                id="platform-error"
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
                onClick={closeDialog}
              >
                Cancelar
              </Button>
              <Button
                type="submit"
                disabled={pending || !changed || platformName.trim().length < 2}
              >
                {pending ? "Salvando…" : editing ? "Salvar" : "Adicionar"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
