"use client"

import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  CreateNameDialog,
  SearchSelect,
} from "@/components/listed/movement-form"
import { FieldError } from "@/components/shared/field-input"
import type { MovementForm } from "@/hooks/use-movement-form"
import {
  accountLabel,
  placeChoiceLabel,
  placeKey,
  placeLabel,
  severalPortfolios,
  type Place,
} from "@/lib/investments/movement-place"

/** The portfolio (among several) and the platform, each with "Adicionar". */
export function PlaceFields({
  idPrefix,
  form,
}: {
  idPrefix: string
  form: MovementForm
}) {
  return (
    <>
      {form.hasPortfolioChoice ? (
        <SearchSelect
          id={`${idPrefix}-portfolio`}
          name="portfolio_id"
          error={form.problem(`${idPrefix}-portfolio`, !form.portfolioId)}
          label="Portfólio"
          options={form.portfolios.map((item) => ({
            value: String(item.id),
            label: item.name,
          }))}
          value={form.portfolioId}
          onChange={form.setPortfolioId}
          onAdd={(name) => form.openDialog("portfolio", name)}
          buttonRef={form.portfolioRef}
        />
      ) : null}
      <SearchSelect
        id={`${idPrefix}-account`}
        name="investment_account_id"
        error={form.problem(`${idPrefix}-account`, !form.accountId)}
        label="Plataforma"
        options={form.accounts.map((item) => ({
          value: String(item.id),
          label: accountLabel(item),
          detail: item.default_currency,
        }))}
        value={form.accountId}
        onChange={form.setAccountId}
        onAdd={(name) => form.openDialog("account", name)}
        buttonRef={form.accountRef}
      />
    </>
  )
}

/** Where a title is held, for a sale or redemption: fixed as text with one
 * place, a select among several (disabled until the title is chosen). */
export function HoldingChoice({
  id,
  form,
  choices,
  chosen,
  onChoose,
}: {
  id: string
  form: MovementForm
  choices: Place[]
  chosen: Place | undefined
  onChoose: (next: Place) => void
}) {
  const withPortfolio = severalPortfolios(choices)
  const label = (item: Place) =>
    placeLabel(item, form.portfolios, form.accounts, withPortfolio)
  const choiceLabel = placeChoiceLabel(withPortfolio)
  if (choices.length === 1) {
    return (
      <div className="grid gap-2 sm:col-span-2">
        <span className="text-sm leading-none font-medium">{choiceLabel}</span>
        <p className="truncate">{label(choices[0])}</p>
      </div>
    )
  }
  return (
    <div className="grid gap-2 sm:col-span-2">
      <Label htmlFor={id}>{choiceLabel}</Label>
      <Select
        name="holding"
        value={chosen ? placeKey(chosen) : null}
        items={choices.map((item) => ({
          value: placeKey(item),
          label: label(item),
        }))}
        onValueChange={(value) => {
          const next = choices.find((item) => placeKey(item) === value)
          if (next) onChoose(next)
        }}
        disabled={choices.length === 0}
      >
        <SelectTrigger
          id={id}
          aria-required="true"
          {...form.invalid(id, !chosen, `${id}-help`)}
          className="w-full"
        >
          <SelectValue
            placeholder={
              choices.length === 0
                ? "Escolha antes o título"
                : "Escolha a plataforma"
            }
          />
        </SelectTrigger>
        <SelectContent>
          {choices.map((item) => (
            <SelectItem key={placeKey(item)} value={placeKey(item)}>
              {label(item)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <FieldError id={id} message={form.problem(id, !chosen)} />
      <p id={`${id}-help`} className="text-sm text-muted-foreground">
        Só as plataformas com este título.
      </p>
    </div>
  )
}

/** The dialog's footer: "Cancelar" and the action, named by what it does. */
export function MovementFormFooter({
  form,
  editing,
  action,
  onCancel,
}: {
  form: MovementForm
  editing: boolean
  /** "Registrar resgate", "Registrar compra"… */
  action: string
  onCancel?: () => void
}) {
  return (
    <div className="-mx-4 -mb-4 flex flex-col-reverse gap-2 rounded-b-xl border-t bg-muted/50 p-4 sm:flex-row sm:justify-end">
      <Button
        type="button"
        variant="outline"
        disabled={form.pending}
        onClick={onCancel}
      >
        Cancelar
      </Button>
      <Button type="submit" disabled={form.pending}>
        {form.pending
          ? editing
            ? "Salvando…"
            : "Registrando…"
          : editing
            ? "Salvar alterações"
            : action}
      </Button>
    </div>
  )
}

/** The form's error, before the footer. */
export function MovementFormError({ form }: { form: MovementForm }) {
  return form.error ? (
    <p role="alert" className="text-sm text-destructive">
      {form.error}
    </p>
  ) : null
}

/** The dialog that adds a portfolio or a platform from the form. */
export function PlaceDialog({ form }: { form: MovementForm }) {
  const { dialog } = form
  return dialog ? (
    <CreateNameDialog
      key={`${dialog.kind}-${dialog.suggestion}`}
      open
      kind={dialog.kind}
      suggestion={dialog.suggestion}
      pending={form.dialogPending}
      error={form.dialogError}
      onClose={form.closeDialog}
      onSave={(name) => void form.saveRelated(name)}
    />
  ) : null
}
