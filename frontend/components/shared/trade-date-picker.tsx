"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import { CalendarIcon } from "lucide-react"
import { Calendar } from "@/components/ui/calendar"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { retypeDate } from "@/lib/shared/date-typing"
import { historyDate } from "@/lib/investments/history"
import type { MarketCalendar } from "@/lib/api"
import { apiResult } from "@/lib/client"

const FIRST_YEAR = 1990
/** How long (ms) typing must pause before the field says what is wrong with
 * the date: retyping a digit passes through weekends and holidays. */
export const DATE_FEEDBACK_DELAY = 500
// A maturity goes up to 40 years ahead (the backend's limit).
const FUTURE_YEARS = 41

/** Which days the field takes: B3 sessions (exchange trades), national
 * banking days (banks and CETIP, open on 24/12, 31/12 and B3's local
 * holidays), or any day (a maturity). */
export type DateCalendar = "B3" | "ANBIMA" | "any"

// Closed weekdays per calendar and year, shared by every picker on the page.
const closedByYear = new Map<string, Promise<string[]>>()

function closedDays(calendar: DateCalendar, year: number): Promise<string[]> {
  if (calendar === "any") return Promise.resolve([])
  const key = `${calendar}:${year}`
  let request = closedByYear.get(key)
  if (!request) {
    request = apiResult<MarketCalendar>("/api/market-calendar", {
      query: { year, market: calendar },
    })
      .then(({ ok, body }) => (ok ? (body?.closed ?? []) : []))
      .catch(() => {
        closedByYear.delete(key) // Try again on the next look.
        return []
      })
    closedByYear.set(key, request)
  }
  return request
}

const iso = (day: Date) => day.toLocaleDateString("en-CA")

/** Today, or the Friday before on a weekend: what an operation's date
 * opens on, instead of a day the field would refuse. */
export function lastWeekday(): string {
  const day = new Date()
  const back = day.getDay() === 0 ? 2 : day.getDay() === 6 ? 1 : 0
  day.setDate(day.getDate() - back)
  return iso(day)
}
const parse = (value: string) => new Date(`${value}T12:00:00`)
const shown = (value: string) => (value ? historyDate(value) : "")

/** "17052019" -> "17/05/2019", as typed so far. */
function masked(digits: string) {
  return [digits.slice(0, 2), digits.slice(2, 4), digits.slice(4, 8)]
    .filter(Boolean)
    .join("/")
}

/** The ISO date of a complete "dd/mm/aaaa", or null when no such day exists. */
function typedDate(digits: string): string | null {
  const [day, month, year] = [
    Number(digits.slice(0, 2)),
    Number(digits.slice(2, 4)),
    Number(digits.slice(4, 8)),
  ]
  const date = new Date(year, month - 1, day, 12)
  if (
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day
  ) {
    return null
  }
  return iso(date)
}

type Limits = {
  calendar: DateCalendar
  future: boolean
  min?: string
  minReason?: string
  max?: string
  maxReason?: string
}

/** Why a typed day cannot be taken, or null when it can. */
async function dayProblem(value: string, today: string, limits: Limits) {
  const { calendar, future, min, minReason, max, maxReason } = limits
  if (!future && value > today) return "A data não pode ser futura."
  if (max && value > max)
    return maxReason ?? `Use uma data até ${historyDate(max)}.`
  if (min && value < min)
    return minReason ?? `Use uma data a partir de ${historyDate(min)}.`
  const day = parse(value)
  if (day.getFullYear() < FIRST_YEAR)
    return `Use uma data a partir de ${FIRST_YEAR}.`
  if (calendar === "any") return null
  const weekend = day.getDay() === 0 || day.getDay() === 6
  if (
    weekend ||
    (await closedDays(calendar, day.getFullYear())).includes(value)
  ) {
    return calendar === "B3"
      ? `Não houve pregão na B3 em ${historyDate(value)}.`
      : `${historyDate(value)} não foi dia útil.`
  }
  return null
}

/** A date typed as dd/mm/aaaa or picked on the calendar. By default the
 * trade date: only B3 sessions (no weekends, holidays or future days). */
export function TradeDatePicker({
  id,
  name,
  value,
  onChange,
  problem: refusal,
  invalid,
  describedBy,
  calendar = "B3",
  future = false,
  optional = false,
  min,
  minReason,
  max,
  maxReason,
}: {
  id: string
  /** The field's name, as the API calls the date. */
  name: string
  value: string
  onChange: (value: string) => void
  /** What the form or the server found wrong with the date. */
  problem?: string
  invalid?: boolean
  describedBy?: string
  /** The days it takes; B3 sessions by default. */
  calendar?: DateCalendar
  /** Days after today too: a maturity. */
  future?: boolean
  /** May stay empty; a date typed still has to be whole. */
  optional?: boolean
  /** The first day it may take (ISO). */
  min?: string
  /** What a typed day before `min` reads. */
  minReason?: string
  /** The last day it may take (ISO), before today: a fund's last quota. */
  max?: string
  /** What a typed day after `max` reads. */
  maxReason?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = value ? parse(value) : undefined
  const [month, setMonth] = useState<Date>(selected ?? new Date())
  const [closed, setClosed] = useState<Set<string>>(new Set())
  const now = useMemo(() => parse(iso(new Date())), [])
  // The last day the calendar offers: today (decades ahead, for a
  // maturity), or ``max`` when it comes first.
  const today = useMemo(() => {
    const last = future
      ? new Date(now.getFullYear() + FUTURE_YEARS, 11, 31, 12)
      : now
    return max && max < iso(last) ? parse(max) : last
  }, [future, max, now])
  const first = useMemo(
    () => (min && min > `${FIRST_YEAR}-01-01` ? parse(min) : undefined),
    [min]
  )
  const [text, setText] = useState(shown(value))
  // What is wrong with the typed date, at once; the field shows it (`error`)
  // only after typing pauses, or on leaving the field.
  const [problem, setProblem] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    const timer = window.setTimeout(
      () => setError(problem),
      DATE_FEEDBACK_DELAY
    )
    return () => window.clearTimeout(timer)
  }, [problem, text])
  // Only the latest typed date may settle the field.
  const typing = useRef(0)
  const shownYear = month.getFullYear()
  // A date set from outside (or picked) replaces what was typed.
  const [settled, setSettled] = useState(value)
  if (value !== settled) {
    setSettled(value)
    setText(shown(value))
    setProblem(null)
    setError(null)
  }
  useEffect(() => {
    let active = true
    // The shown month, and its neighbor years for the outside days.
    void Promise.all(
      [shownYear - 1, shownYear, shownYear + 1]
        .filter((year) => year >= FIRST_YEAR && year <= today.getFullYear())
        .map((year) => closedDays(calendar, year))
    ).then((lists) => {
      if (active) setClosed(new Set(lists.flat()))
    })
    return () => {
      active = false
    }
  }, [calendar, shownYear, today])

  async function type(input: HTMLInputElement) {
    const raw = input.value
    let digits: string
    const parts = raw.split("/")
    if (parts.length === 3 && text.split("/").length === 3) {
      // Both slashes still in place: the day, month or year being retyped
      // stays where it is, instead of every digit shifting into the next part.
      const edited = retypeDate(
        raw,
        input.selectionStart ?? raw.length,
        raw.length > text.length
      )
      setText(edited.text)
      // React puts the caret at the end when it rewrites the value.
      requestAnimationFrame(() =>
        input.setSelectionRange(edited.caret, edited.caret)
      )
      const [day, month, year] = edited.text.split("/")
      digits =
        day.length === 2 && month.length === 2 ? `${day}${month}${year}` : ""
    } else {
      digits = raw.replace(/\D/g, "").slice(0, 8)
      // Erasing a slash erases the digit before it.
      const previous = text.replace(/\D/g, "")
      if (raw.length < text.length && digits === previous)
        digits = digits.slice(0, -1)
      setText(masked(digits))
    }
    const attempt = ++typing.current
    setProblem(null)
    // Until it names a day it takes, the field holds no date: the form must
    // not keep (and submit) the previous one.
    const settle = (next: string) => {
      setSettled(next)
      if (next !== value) onChange(next)
    }
    if (digits.length < 8) {
      settle("")
      return
    }
    const typed = typedDate(digits)
    const found = typed
      ? await dayProblem(typed, iso(now), {
          calendar,
          future,
          min,
          minReason,
          max,
          maxReason,
        })
      : "Data inválida."
    if (attempt !== typing.current) return
    if (found || !typed) {
      setProblem(found)
      settle("")
      return
    }
    settle(typed)
  }

  // Text that names no day it takes is as missing as an empty field: the
  // browser stops the submit there and the field says why.
  const inputRef = useRef<HTMLInputElement>(null)
  useEffect(() => {
    inputRef.current?.setCustomValidity(
      value || (optional && !text)
        ? ""
        : (problem ?? "Informe a data completa (dd/mm/aaaa).")
    )
  }, [value, problem, optional, text])
  // A day picked on the calendar answers the refusal, as typing does.
  const [answered, setAnswered] = useState<string>()
  if (!refusal && answered) setAnswered(undefined)
  const shownError = error ?? (refusal && refusal !== answered ? refusal : null)
  const errorId = `${id}-error`
  return (
    <>
      <InputGroup>
        <InputGroupInput
          ref={inputRef}
          id={id}
          name={name}
          required={!optional}
          onInvalid={(event) => setError(event.currentTarget.validationMessage)}
          inputMode="numeric"
          autoComplete="off"
          placeholder="dd/mm/aaaa"
          className="tabular-nums"
          value={text}
          aria-invalid={invalid || !!shownError || undefined}
          aria-describedby={
            [shownError ? errorId : null, describedBy]
              .filter(Boolean)
              .join(" ") || undefined
          }
          onChange={(event) => void type(event.target)}
          onBlur={() => {
            const next =
              text && text.replace(/\D/g, "").length < 8
                ? "Informe a data completa (dd/mm/aaaa)."
                : problem
            setProblem(next)
            setError(next)
          }}
        />
        <InputGroupAddon align="inline-end">
          <Popover
            open={open}
            onOpenChange={(next) => {
              setOpen(next)
              if (next && selected) setMonth(selected)
            }}
          >
            <PopoverTrigger
              render={
                <InputGroupButton
                  size="icon-xs"
                  aria-label="Abrir calendário"
                />
              }
            >
              <CalendarIcon
                aria-hidden="true"
                className="size-4 text-muted-foreground"
              />
            </PopoverTrigger>
            <PopoverContent align="end" className="w-auto p-3">
              <Calendar
                mode="single"
                required
                selected={selected}
                month={month}
                onMonthChange={setMonth}
                captionLayout="dropdown"
                // Month and year read as text with a chevron, not as boxed fields.
                classNames={{
                  dropdown_root:
                    "relative rounded-md hover:bg-accent focus-within:ring-2 focus-within:ring-ring",
                }}
                startMonth={first ?? new Date(FIRST_YEAR, 0)}
                endMonth={today}
                disabled={[
                  ...(calendar === "any" ? [] : [{ dayOfWeek: [0, 6] }]),
                  { after: today },
                  ...(first ? [{ before: first }] : []),
                  (day: Date) => closed.has(iso(day)),
                ]}
                onSelect={(day) => {
                  if (!day) return
                  typing.current++
                  setText(shown(iso(day)))
                  setProblem(null)
                  setError(null)
                  setAnswered(refusal)
                  onChange(iso(day))
                  setOpen(false)
                }}
              />
            </PopoverContent>
          </Popover>
        </InputGroupAddon>
      </InputGroup>
      {shownError ? (
        <p id={errorId} className="text-sm text-destructive">
          {shownError}
        </p>
      ) : null}
    </>
  )
}
