"use client"

import { useId, useRef, useState, useTransition } from "react"
import { useMoney } from "@/components/shell/hidden-values"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { FileUp, X } from "lucide-react"
import { Button } from "@/components/ui/button"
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
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Metric } from "@/components/shared/metric-grid"
import { PageHeader } from "@/components/shared/page-header"
import { historyDate } from "@/lib/investments/history"
import { apiErrorMessage } from "@/lib/api-error"
import { quantityFormat } from "@/lib/investments/format"
import { formatCnpj } from "@/lib/account/cnpj"
import {
  compareDecimalValues,
  sumDecimals,
} from "@/lib/investments/position-summary"
import type {
  BrokerageFilePreview,
  BrokerageNotePreview,
  BrokerageSecurity,
  BrokerageTickerCheck,
  InvestmentAccount,
  PortfolioOverview,
  BrokerageImport,
  BrokerageImportPreview,
  ShortSaleRefusal,
} from "@/lib/api"
import { apiResult } from "@/lib/client"

const MAX_FILES = 60
const TICKER_PATTERN = /^[A-Z0-9]{4}\d{1,2}$/
const MAX_BYTES = 10 * 1024 * 1024

// Intl accepts exact decimal strings at runtime; TS's signature wants number.
const decimal = (value: string) => value as unknown as number

/** A value the note did not state shows as a dash. */
type Format = ReturnType<typeof useMoney>["investmentMoney"]

function amount(value: string | null, format: Format) {
  return value == null ? "—" : format(value, "BRL")
}

/** Withholding is usually zero; a dash keeps the column quiet. */
function tax(value: string | null, format: Format) {
  return value != null && compareDecimalValues(value, "0") !== 0 ? (
    amount(value, format)
  ) : (
    <>
      <span aria-hidden="true">—</span>
      <span className="sr-only">Sem IRRF</span>
    </>
  )
}

function settlement(value: string, format: Format) {
  return `${amount(value.replace("-", ""), format)} ${value.startsWith("-") ? "a pagar" : "a receber"}`
}

/** Shared by every note, so columns line up from one note to the next. */
const NOTE_COLUMNS = ["14%", "16%", "14%", "14%", "16%", "13%", "13%"]

function accountLabel(item: InvestmentAccount) {
  const name = item.institution?.name ?? "Conta sem instituição"
  return item.nickname ? `${name} · ${item.nickname}` : name
}

function readBase64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "")
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

type Upload = { name: string; document: string; password: string }

export function BrokerageNoteImport({
  overview,
  initialPortfolioId,
}: {
  overview: PortfolioOverview
  initialPortfolioId?: number
}) {
  const { investmentMoney } = useMoney()
  const router = useRouter()
  const fileId = useId()
  const accounts = overview.accounts.filter(
    (item) => item.default_currency === "BRL"
  )
  const [portfolioId, setPortfolioId] = useState(
    String(
      initialPortfolioId ??
        (overview.portfolios.length === 1 ? overview.portfolios[0].id : "")
    )
  )
  const [uploads, setUploads] = useState<Upload[]>([])
  // Notes the investor took out of the batch; the rest of their PDF stays.
  const [excluded, setExcluded] = useState<string[]>([])
  const [files, setFiles] = useState<BrokerageFilePreview[] | null>(null)
  const [dragging, setDragging] = useState(false)
  const [choices, setChoices] = useState<Record<string, string>>({})
  const [passwords, setPasswords] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)
  // Validating the notes (preview, again after each ticker) and importing
  // them are told apart on the button; either one holds the inputs.
  const [checking, setChecking] = useState(false)
  const [importing, setImporting] = useState(false)
  // After the import, until the investments list shows: router.push does not wait.
  const [navigating, startNavigation] = useTransition()
  const pending = checking || importing || navigating
  // Set when the import would open short positions and needs confirmation;
  // it holds only for the notes and choices it was given for.
  const [shortWarning, setShortWarning] = useState<{
    message: string
    key: string
  } | null>(null)
  // Older notes name securities by trading name; the investor confirms tickers.
  // Every security that needed a ticker stays listed, so it can be changed.
  const [securities, setSecurities] = useState<BrokerageSecurity[]>([])
  const [tickerDrafts, setTickerDrafts] = useState<Record<string, string>>({})
  const [tickers, setTickers] = useState<Record<string, string>>({})
  // What B3's quotes say of each chosen ticker, and of codes the notes print.
  const [tickerChecks, setTickerChecks] = useState<
    Record<string, BrokerageTickerCheck>
  >({})
  const [listingProblems, setListingProblems] = useState<string[]>([])
  // Choices typed but not yet previewed, and the latest preview request.
  const nextTickers = useRef<Record<string, string>>({})
  const tickerTimer = useRef<number | undefined>(undefined)
  const previewRequest = useRef(0)
  const listed = useRef(new Set<string>())

  async function loadPreview(
    items: Upload[],
    tickerChoices: Record<string, string> = tickers,
    excludedNotes: string[] = excluded
  ) {
    const request = ++previewRequest.current
    nextTickers.current = tickerChoices
    setChecking(true)
    setError(null)
    try {
      let choices = tickerChoices
      let payload: BrokerageImportPreview | null

      const added: BrokerageSecurity[] = []
      const suggested: Record<string, string> = {}
      // A single suggestion fills the field and is applied right away: the
      // notes are read again with it, and only that reading is shown, so the
      // table does not flash the security's name before its ticker.
      for (;;) {
        const response = await apiResult("/api/brokerage-notes/preview", {
          method: "POST",
          body: {
            files: items.map((item) => ({
              name: item.name,
              document: item.document,
              password: item.password || null,
            })),
            ticker_choices: choices,
            excluded_notes: excludedNotes,
          },
        })
        payload = response.body as BrokerageImportPreview | null
        if (request !== previewRequest.current) return
        if (!response.ok || !payload) {
          setError(apiErrorMessage(payload, "Não foi possível ler as notas."))
          return
        }
        const fresh = (
          (payload.securities ?? []) as BrokerageSecurity[]
        ).filter(
          (item) =>
            !listed.current.has(item.specification) &&
            !added.some((seen) => seen.specification === item.specification)
        )
        added.push(...fresh)
        const single = fresh.filter((item) => item.suggestions.length === 1)
        if (!single.length) break
        for (const item of single)
          suggested[item.specification] = item.suggestions[0].ticker
        choices = { ...choices, ...suggested }
        nextTickers.current = choices
      }
      added.forEach((item) => listed.current.add(item.specification))
      setFiles(payload.files as BrokerageFilePreview[])
      setTickers(choices)
      setTickerChecks(
        Object.fromEntries(
          ((payload.ticker_checks ?? []) as BrokerageTickerCheck[]).map(
            (item) => [item.specification, item]
          )
        )
      )
      setListingProblems((payload.listing_problems ?? []) as string[])
      if (added.length) {
        setSecurities((current) => [...current, ...added])
        setTickerDrafts((current) => ({
          ...Object.fromEntries(added.map((item) => [item.specification, ""])),
          ...suggested,
          ...current,
        }))
      }
    } catch {
      if (request === previewRequest.current)
        setError("Não foi possível conectar ao Cotinga.")
    } finally {
      if (request === previewRequest.current) setChecking(false)
    }
  }

  function changeTicker(key: string, value: string) {
    setTickerDrafts((current) => ({ ...current, [key]: value }))
    const ticker = value.trim().toUpperCase()
    const next = { ...nextTickers.current }
    if (TICKER_PATTERN.test(ticker)) next[key] = ticker
    else delete next[key]
    if (next[key] === nextTickers.current[key]) return
    nextTickers.current = next
    window.clearTimeout(tickerTimer.current)
    tickerTimer.current = window.setTimeout(
      () => void loadPreview(uploads, next),
      400
    )
  }

  async function chooseFiles(list: FileList | File[] | null) {
    previewRequest.current++
    setChecking(false)
    setUploads([])
    setExcluded([])
    setFiles(null)
    setChoices({})
    setPasswords({})
    setSecurities([])
    listed.current = new Set()
    window.clearTimeout(tickerTimer.current)
    setTickerDrafts({})
    setTickers({})
    setError(null)
    const selected = Array.from(list ?? [])
    if (!selected.length) return
    if (selected.length > MAX_FILES) {
      setError(`Envie no máximo ${MAX_FILES} notas por vez.`)
      return
    }
    const large = selected.find((file) => file.size > MAX_BYTES)
    if (large) {
      setError(`${large.name} passa de 10 MB. Envie só a nota de corretagem.`)
      return
    }
    const items = await Promise.all(
      selected.map(async (file) => ({
        name: file.name,
        document: await readBase64(file),
        password: "",
      }))
    )
    setUploads(items)
    await loadPreview(items, {})
  }

  /** Takes a PDF out of the batch; the others are read again without it. */
  function removeFile(index: number) {
    const items = uploads.filter((_, i) => i !== index)
    if (!items.length) return void chooseFiles(null)
    setUploads(items)
    setFiles((current) => current?.filter((_, i) => i !== index) ?? null)
    void loadPreview(items)
  }

  /** Takes one note out of the batch; a PDF left with none goes with it. */
  function removeNote(key: string) {
    const next = [...excluded, key]
    const emptied = new Set(
      (files ?? []).flatMap((file, index) =>
        !file.error &&
        file.notes.length &&
        file.notes.every((note) => next.includes(note.key))
          ? [index]
          : []
      )
    )
    const items = uploads.filter((_, i) => !emptied.has(i))
    if (!items.length) return void chooseFiles(null)
    setExcluded(next)
    setUploads(items)
    setChoices((current) =>
      Object.fromEntries(
        Object.entries(current).filter(([item]) => item !== key)
      )
    )
    setFiles(
      (current) =>
        current
          ?.filter((_, i) => !emptied.has(i))
          .map((file) => ({
            ...file,
            notes: file.notes.filter((note) => note.key !== key),
          })) ?? null
    )
    void loadPreview(items, tickers, next)
  }

  function unlock(index: number) {
    const items = uploads.map((item, i) =>
      i === index ? { ...item, password: passwords[item.name] ?? "" } : item
    )
    setUploads(items)
    void loadPreview(items)
  }

  const inputsKey = JSON.stringify([
    portfolioId,
    uploads.map((item) => item.name),
    excluded,
    choices,
    tickers,
  ])
  const shortPending = shortWarning?.key === inputsKey

  async function submit(allowShortSales = false) {
    setImporting(true)
    setError(null)
    setShortWarning(null)
    try {
      const response = await apiResult("/api/brokerage-notes", {
        method: "POST",
        body: {
          files: uploads.map((item) => ({
            name: item.name,
            document: item.document,
            password: item.password || null,
          })),
          portfolio_id: Number(portfolioId),
          account_choices: Object.fromEntries(
            Object.entries(choices).map(([key, value]) => [key, Number(value)])
          ),
          allow_short_sales: allowShortSales,
          ticker_choices: tickers,
          excluded_notes: excluded,
        },
      })
      const payload = response.body as
        (BrokerageImport & { detail?: ShortSaleRefusal }) | null
      if (!response.ok) {
        if (payload?.detail?.code === "short_sale_required") {
          setShortWarning({ message: payload.detail.message, key: inputsKey })
          return
        }
        setError(
          apiErrorMessage(payload, "Não foi possível importar as notas.")
        )
        return
      }
      const params = new URLSearchParams()
      if (overview.portfolios.length > 1)
        params.set("portfolio_id", portfolioId)
      if (payload?.closed_positions)
        params.set("closed", String(payload.closed_positions))
      // The investments list is rendered on request: it arrives with the import.
      startNavigation(() =>
        router.push(`/investments${params.size ? `?${params}` : ""}`)
      )
    } catch {
      setError("Não foi possível conectar ao Cotinga.")
    } finally {
      setImporting(false)
    }
  }

  const notes = (files ?? [])
    .flatMap((file) => file.notes)
    .sort(
      (a, b) =>
        a.trading_date.localeCompare(b.trading_date) ||
        a.note_number.localeCompare(b.note_number)
    )
  const fresh = notes.filter((note) => !note.already_imported)
  // A security only a removed note named no longer needs a ticker.
  const named = new Set(
    notes.flatMap((note) => note.movements.map((item) => item.specification))
  )
  const pendingSecurities = securities.filter((item) =>
    named.has(item.specification)
  )
  const repeated = notes.length - fresh.length
  const failed = (files ?? []).filter((file) => file.error)
  const unresolved = fresh.filter(
    (note) => note.account_status === "choose" && !choices[note.key]
  )
  const ready =
    !pending &&
    failed.length === 0 &&
    fresh.length > 0 &&
    fresh.every((note) => note.issues.length === 0) &&
    unresolved.length === 0 &&
    listingProblems.length === 0 &&
    Object.values(tickerChecks).every(
      (item) => !item.problem || tickers[item.specification] !== item.ticker
    ) &&
    fresh.every((note) => note.movements.every((item) => item.ticker)) &&
    pendingSecurities.every(
      (item) =>
        tickers[item.specification] ===
        (tickerDrafts[item.specification] ?? "").trim().toUpperCase()
    ) &&
    Boolean(portfolioId)

  const operations = fresh.reduce(
    (count, note) => count + note.movements.length,
    0
  )
  const net = fresh.every((note) => note.net_amount != null)
    ? sumDecimals(fresh.map((note) => note.net_amount!))
    : null
  const cancel = (
    <Button
      variant="outline"
      nativeButton={false}
      render={
        <Link
          href={`/investments${initialPortfolioId ? `?portfolio_id=${initialPortfolioId}` : ""}`}
        />
      }
    >
      Cancelar
    </Button>
  )
  const importButton = (
    <Button disabled={!ready} onClick={() => void submit(shortPending)}>
      {importing || navigating
        ? "Importando…"
        : checking
          ? "Validando notas…"
          : shortPending
            ? "Importar como venda a descoberto"
            : fresh.length > 1
              ? `Importar ${fresh.length} notas`
              : "Importar nota"}
    </Button>
  )

  return (
    <div className="grid w-full gap-8">
      <PageHeader
        title="Importar notas de corretagem"
        description="PDFs no padrão SINACOR (BTG, XP e a maioria das corretoras). Os arquivos são lidos e descartados; só as operações ficam salvas."
      />
      {overview.portfolios.length > 1 ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="grid gap-2">
            <Label htmlFor="import-portfolio">Portfólio</Label>
            <Select
              value={portfolioId}
              items={overview.portfolios.map((item) => ({
                value: String(item.id),
                label: item.name,
              }))}
              onValueChange={(value) => value && setPortfolioId(value)}
            >
              <SelectTrigger id="import-portfolio" className="w-full">
                <SelectValue placeholder="Escolha o portfólio" />
              </SelectTrigger>
              <SelectContent>
                {overview.portfolios.map((item) => (
                  <SelectItem key={item.id} value={String(item.id)}>
                    {item.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
      ) : null}

      <div className="grid gap-3">
        <Label htmlFor={fileId} className="sr-only">
          Notas de corretagem (PDF)
        </Label>
        <label
          htmlFor={fileId}
          data-dragging={dragging || undefined}
          onDragOver={(event) => {
            if (pending) return
            event.preventDefault()
            event.dataTransfer.dropEffect = "copy"
            setDragging(true)
          }}
          onDragLeave={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget as Node))
              setDragging(false)
          }}
          onDrop={(event) => {
            event.preventDefault()
            setDragging(false)
            if (pending) return
            const dropped = Array.from(event.dataTransfer.files)
            const pdfs = dropped.filter(
              (file) =>
                file.type === "application/pdf" ||
                file.name.toLowerCase().endsWith(".pdf")
            )
            if (pdfs.length < dropped.length) {
              setFiles(null)
              setError("Envie só arquivos PDF.")
              return
            }
            void chooseFiles(pdfs)
          }}
          className={`flex cursor-pointer items-center rounded-lg border border-dashed border-input text-sm text-muted-foreground transition-colors focus-within:ring-2 focus-within:ring-ring hover:bg-muted/50 data-dragging:border-ring data-dragging:bg-muted ${uploads.length === 0 ? "flex-col gap-2 px-4 py-10 text-center" : "gap-3 px-4 py-3"}`}
        >
          <FileUp className="size-5 shrink-0" aria-hidden="true" />
          {uploads.length === 0 ? (
            <>
              <span className="font-medium text-foreground">
                Arraste os PDFs aqui ou clique para escolher
              </span>
              <span>Notas SINACOR em PDF, uma ou mais</span>
            </>
          ) : (
            <>
              <span className="min-w-0 truncate text-foreground">
                {uploads.length === 1
                  ? uploads[0].name
                  : `${uploads.length} arquivos`}
              </span>
              <span className="ml-auto shrink-0 underline underline-offset-4">
                Trocar
              </span>
            </>
          )}
          <input
            id={fileId}
            type="file"
            multiple
            accept="application/pdf,.pdf"
            className="sr-only"
            disabled={pending}
            onChange={(event) => void chooseFiles(event.target.files)}
          />
        </label>
        {/* Always there, so that what appears in it is announced. */}
        <div role="status" className="contents">
          {pending && !files ? (
            <p className="text-sm text-muted-foreground">Lendo as notas…</p>
          ) : null}
          {repeated ? (
            <p className="text-sm text-muted-foreground">
              {repeated === 1
                ? "1 nota já importada ou repetida será ignorada."
                : `${repeated} notas já importadas ou repetidas serão ignoradas.`}
            </p>
          ) : null}
        </div>
        {failed.length ? (
          <ul role="alert" className="grid gap-3 text-sm">
            {failed.map((file) => {
              const index = (files ?? []).indexOf(file)
              return (
                <li key={`${file.name}-${index}`} className="grid gap-2">
                  <div className="flex items-start justify-between gap-2">
                    <p
                      id={`note-error-${index}`}
                      className="min-w-0 text-destructive"
                    >
                      {file.name}: {file.error}
                    </p>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      disabled={pending}
                      aria-label={`Remover ${file.name} da importação`}
                      title="Remover da importação"
                      onClick={() => removeFile(index)}
                    >
                      <X aria-hidden="true" />
                    </Button>
                  </div>
                  {file.password_required ? (
                    <form
                      className="flex flex-wrap items-end gap-2"
                      onSubmit={(event) => {
                        event.preventDefault()
                        unlock(index)
                      }}
                    >
                      <div className="grid gap-2">
                        <Label htmlFor={`password-${index}`}>
                          Senha do PDF
                        </Label>
                        <Input
                          id={`password-${index}`}
                          name="pdf_password"
                          aria-describedby={`note-error-${index}`}
                          type="password"
                          autoComplete="off"
                          value={passwords[file.name] ?? ""}
                          onChange={(event) =>
                            setPasswords((current) => ({
                              ...current,
                              [file.name]: event.target.value,
                            }))
                          }
                        />
                      </div>
                      <Button
                        type="submit"
                        variant="outline"
                        disabled={pending}
                        aria-label={`Abrir nota ${file.name}`}
                      >
                        Abrir nota
                      </Button>
                    </form>
                  ) : null}
                </li>
              )
            })}
          </ul>
        ) : null}
      </div>

      {fresh.length > 0 ? (
        <section
          aria-label="Resumo da importação"
          className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4 border-b pb-6"
        >
          <dl className="flex min-w-0 flex-wrap gap-x-8 gap-y-6">
            <Metric label="Notas" value={fresh.length} />
            <Metric label="Operações" value={operations} />
            <Metric
              label="Líquido total"
              value={
                net == null ? "Indisponível" : settlement(net, investmentMoney)
              }
            />
          </dl>
          <div className="flex flex-wrap gap-2">
            {cancel}
            {importButton}
          </div>
        </section>
      ) : null}
      {error ? (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
      {listingProblems.length ? (
        <p role="alert" className="text-sm text-destructive">
          {listingProblems.join(" ")} Confira o código impresso na nota.
        </p>
      ) : null}
      {shortPending && shortWarning ? (
        <p role="status" className="rounded-lg border px-4 py-3 text-sm">
          {shortWarning.message}
        </p>
      ) : null}
      {pendingSecurities.length ? (
        <TickerConfirmation
          securities={pendingSecurities}
          drafts={tickerDrafts}
          checks={tickerChecks}
          onChange={changeTicker}
        />
      ) : null}
      {notes.map((note, index) =>
        note.already_imported ? null : (
          <NoteSection
            key={`${note.key}-${index}`}
            note={note}
            accounts={accounts}
            choice={choices[note.key]}
            onChoose={(value) =>
              setChoices((current) => ({ ...current, [note.key]: value }))
            }
            onRemove={() => removeNote(note.key)}
            disabled={pending}
          />
        )
      )}

      {fresh.length === 0 ? (
        <div className="flex flex-wrap justify-end gap-2">{cancel}</div>
      ) : null}
    </div>
  )
}

function NoteSection({
  note,
  accounts,
  choice,
  onChoose,
  onRemove,
  disabled,
}: {
  note: BrokerageNotePreview
  accounts: InvestmentAccount[]
  choice: string | undefined
  onChoose: (value: string) => void
  onRemove: () => void
  disabled: boolean
}) {
  const { investmentMoney } = useMoney()
  const headingId = useId()
  const accountId = useId()
  const broker =
    note.institution_name ??
    note.broker_name ??
    (note.broker_tax_id ? `CNPJ ${formatCnpj(note.broker_tax_id)}` : null)
  return (
    <section aria-labelledby={headingId} className="grid gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id={headingId} className="text-lg font-medium">
          Nota {note.note_number} · pregão de {historyDate(note.trading_date)}
        </h2>
        <div className="ml-auto flex items-center gap-2">
          {note.account_status !== "choose" ? (
            <p className="text-sm text-muted-foreground">
              {broker}
              {note.account_status === "create"
                ? " · a conta será criada na importação"
                : ""}
            </p>
          ) : null}
          <Button
            variant="ghost"
            size="icon-sm"
            className="self-center"
            disabled={disabled}
            aria-label={`Remover nota ${note.note_number} da importação`}
            title="Remover da importação"
            onClick={onRemove}
          >
            <X aria-hidden="true" />
          </Button>
        </div>
      </div>
      {note.account_status === "choose" ? (
        <div className="grid max-w-sm gap-2">
          <Label htmlFor={accountId}>Corretora desta nota</Label>
          <Select
            value={choice ?? ""}
            items={accounts.map((item) => ({
              value: String(item.id),
              label: accountLabel(item),
            }))}
            onValueChange={(value) => value && onChoose(value)}
          >
            <SelectTrigger id={accountId} className="w-full">
              <SelectValue placeholder="Escolha a conta" />
            </SelectTrigger>
            <SelectContent>
              {accounts.map((item) => (
                <SelectItem key={item.id} value={String(item.id)}>
                  {accountLabel(item)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-sm text-muted-foreground">
            {broker ? `Na nota: ${broker}. ` : ""}
            Cadastre o CNPJ em{" "}
            <Link className="underline" href="/investment-platforms">
              Plataformas de investimento
            </Link>{" "}
            para reconhecer esta corretora nas próximas importações.
          </p>
        </div>
      ) : null}
      {note.issues.length ? (
        <ul
          role="alert"
          className="grid list-disc gap-1 rounded-lg border border-destructive/40 px-6 py-3 text-sm text-destructive"
        >
          {note.issues.map((issue) => (
            <li key={issue}>{issue}</li>
          ))}
        </ul>
      ) : null}
      <Table className="table-fixed [&_td]:px-3 [&_th]:px-3">
        <TableCaption className="sr-only">
          Operações da nota {note.note_number}
        </TableCaption>
        <colgroup>
          {NOTE_COLUMNS.map((width, index) => (
            <col key={index} style={{ width }} />
          ))}
        </colgroup>
        <TableHeader>
          <TableRow>
            <TableHead scope="col">Ativo</TableHead>
            <TableHead scope="col">Operação</TableHead>
            <TableHead scope="col" className="text-right">
              Quantidade
            </TableHead>
            <TableHead scope="col" className="text-right">
              Preço médio
            </TableHead>
            <TableHead scope="col" className="text-right">
              Valor
            </TableHead>
            <TableHead scope="col" className="text-right">
              Custos
            </TableHead>
            <TableHead scope="col" className="text-right">
              IRRF
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {note.movements.map((item) => (
            <TableRow
              key={`${item.ticker ?? item.specification}-${item.movement_type}`}
            >
              <TableHead scope="row" className="h-auto truncate">
                {item.ticker ?? (
                  <span className="text-muted-foreground">
                    {item.specification}
                    <span className="sr-only">, ticker a confirmar</span>
                  </span>
                )}
              </TableHead>
              <TableCell>
                {item.movement_type === "buy" ? "Compra" : "Venda"}
                {item.day_trade ? (
                  <span className="ml-2 rounded-sm bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                    Day trade
                  </span>
                ) : null}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {quantityFormat.format(decimal(item.quantity))}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {investmentMoney(item.unit_price, "BRL", true)}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {amount(item.gross_value, investmentMoney)}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {amount(item.fees, investmentMoney)}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {tax(item.withholding_tax, investmentMoney)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
        <TableFooter>
          <TableRow>
            <TableCell colSpan={4}>
              Líquido para{" "}
              {note.settlement_date ? historyDate(note.settlement_date) : "—"}:{" "}
              {note.net_amount == null
                ? "—"
                : settlement(note.net_amount, investmentMoney)}
            </TableCell>
            <TableCell className="text-right tabular-nums">
              {note.movements.length > 1 ? (
                amount(note.operations_value, investmentMoney)
              ) : (
                <span className="sr-only">Igual à operação</span>
              )}
            </TableCell>
            <TableCell className="text-right tabular-nums">
              {amount(note.costs, investmentMoney)}
            </TableCell>
            <TableCell className="text-right tabular-nums">
              {tax(note.withholding_tax, investmentMoney)}
            </TableCell>
          </TableRow>
        </TableFooter>
      </Table>
    </section>
  )
}

function TickerConfirmation({
  securities,
  drafts,
  checks,
  onChange,
}: {
  securities: BrokerageSecurity[]
  drafts: Record<string, string>
  checks: Record<string, BrokerageTickerCheck>
  onChange: (key: string, value: string) => void
}) {
  const headingId = useId()
  // Names that B3 suggests the same single code for are one security,
  // printed differently from note to note ("MOVIDA PARTI ON", "MOVIDA ON").
  const groups: BrokerageSecurity[][] = []
  const bySuggestion = new Map<string, BrokerageSecurity[]>()
  for (const item of securities) {
    const only =
      item.suggestions.length === 1 ? item.suggestions[0].ticker : null
    const group = only ? bySuggestion.get(only) : undefined
    if (group) group.push(item)
    else {
      const created = [item]
      groups.push(created)
      if (only) bySuggestion.set(only, created)
    }
  }
  return (
    <section aria-labelledby={headingId} className="grid gap-4">
      <div className="grid gap-1">
        <h2 id={headingId} className="text-lg font-medium">
          Tickers a confirmar
        </h2>
        <p className="text-sm text-muted-foreground">
          As notas trazem o nome do papel, não o código. Confira cada ticker.
        </p>
      </div>
      <ul className="grid gap-3">
        {groups.map((group, index) => {
          const [item] = group
          const inputId = `${headingId}-${index}`
          const hintId = `${inputId}-hint`
          const value = drafts[item.specification] ?? ""
          const ticker = value.trim().toUpperCase()
          const invalid = ticker !== "" && !TICKER_PATTERN.test(ticker)
          const chosen = item.suggestions.find(
            (suggestion) => suggestion.ticker === ticker
          )
          const others = item.suggestions.filter(
            (suggestion) => suggestion !== chosen
          )
          // B3's word on the code chosen, once the preview has checked it.
          const checked = group
            .map((member) => checks[member.specification])
            .filter((check) => check?.ticker === ticker)
          const problem = checked.find((check) => check.problem)?.problem
          const name = checked.find((check) => check.name)?.name
          const change = (next: string) =>
            group.forEach((member) => onChange(member.specification, next))
          return (
            <li
              key={item.specification}
              className="grid gap-x-4 gap-y-1 sm:grid-cols-[minmax(0,16rem)_8rem_minmax(0,1fr)] sm:items-center"
            >
              <Label htmlFor={inputId} className="grid min-w-0 gap-1">
                {group.map((member) => (
                  <span key={member.specification}>{member.specification}</span>
                ))}
              </Label>
              <Input
                id={inputId}
                name="ticker"
                value={value}
                maxLength={6}
                autoComplete="off"
                className="uppercase"
                aria-invalid={invalid || Boolean(problem) || undefined}
                aria-describedby={hintId}
                onChange={(event) => change(event.target.value)}
              />
              <p
                id={hintId}
                className={`min-w-0 text-sm ${invalid || problem ? "text-destructive" : "text-muted-foreground"}`}
              >
                {invalid ? (
                  "Use o código da B3, como ITSA4."
                ) : problem ? (
                  problem
                ) : chosen ? (
                  chosen.name
                ) : name ? (
                  name
                ) : others.length ? (
                  <>
                    {others.length === 1 ? "Sugestão" : "Sugestões"} da B3:{" "}
                    {others.map((suggestion, position) => (
                      <span key={suggestion.ticker}>
                        {position ? ", " : ""}
                        <button
                          type="button"
                          className="rounded-sm underline underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          onClick={() => change(suggestion.ticker)}
                        >
                          {suggestion.ticker}
                        </button>
                        {suggestion.name ? ` (${suggestion.name})` : ""}
                      </span>
                    ))}
                  </>
                ) : ticker ? null : (
                  "Sem sugestão da B3; informe o código usado no pregão."
                )}
              </p>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
