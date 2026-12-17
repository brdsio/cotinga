/** Focuses an element that may still be disabled: fields are while saving,
 * and only the next render enables them. Gives up after a moment. */
export function focusWhenEnabled(
  find: () => HTMLElement | null | undefined,
  attempts = 20
) {
  window.setTimeout(() => {
    const element = find()
    element?.focus()
    if (attempts > 1 && (!element || document.activeElement !== element))
      focusWhenEnabled(find, attempts - 1)
  }, 10)
}

/** The field that needs a correction takes the focus. */
export function focusField(id: string) {
  focusWhenEnabled(() => document.getElementById(id))
}

/** What ties a field to the message about it, besides its own help text. */
export function errorProps(wrong: boolean, errorId: string, help?: string) {
  return {
    "aria-invalid": wrong || undefined,
    "aria-describedby":
      [wrong && errorId, help].filter(Boolean).join(" ") || undefined,
  }
}

/** Errors by the id of the field each one is about. */
export type FieldErrors = Record<string, string>

const places = (count: number) =>
  `Use até ${count} ${count === 1 ? "casa decimal" : "casas decimais"}.`

type Checked = Pick<
  HTMLInputElement,
  "validity" | "validationMessage" | "min" | "step"
>

/** What the browser finds wrong with an input, in the interface's language:
 * its own message follows the browser's and vanishes. */
export function inputMessage({
  validity,
  validationMessage,
  min,
  step,
}: Checked): string {
  if (validity.customError) return validationMessage
  if (validity.badInput) return "Digite um número."
  if (validity.valueMissing) return "Preencha este campo."
  if (validity.rangeUnderflow)
    return Number(min) > 0 && Number(min) < 1
      ? "Use um valor maior que zero."
      : `Use um valor a partir de ${min}.`
  if (validity.stepMismatch)
    return Number(step) === 1
      ? "Use um número inteiro."
      : places(step.split(".")[1]?.length ?? 0)
  return "Confira este campo."
}

type Refusal = {
  loc?: (string | number)[]
  type?: string
  msg?: string
  ctx?: { decimal_places?: number }
}

/** The API's refusal of the data sent (a 422 with a list): what is wrong
 * with each field, by the API's name, and what is about the whole. Only its
 * own validators write for the investor; the others are put in words here. */
export function refusedFields(payload: unknown) {
  const detail = (payload as { detail?: unknown } | null)?.detail
  const fields: Record<string, string> = {}
  let general: string | null = null
  for (const item of Array.isArray(detail) ? (detail as Refusal[]) : []) {
    const own = item.type === "value_error"
    const message = own
      ? (item.msg ?? "").replace(/^Value error, /, "")
      : item.type === "greater_than"
        ? "Use um valor maior que zero."
        : item.type === "greater_than_equal"
          ? "Use um valor a partir de zero."
          : item.type === "decimal_max_places" && item.ctx?.decimal_places
            ? places(item.ctx.decimal_places)
            : item.type === "decimal_max_digits" ||
                item.type === "decimal_whole_digits"
              ? "O número é grande demais."
              : "Confira este campo."
    const name = item.loc?.at(-1)
    // A rule over several fields names only the body.
    if (typeof name === "string" && name !== "body" && name !== "terms")
      fields[name] ??= message
    else if (own) general ??= message
  }
  return { fields, general }
}
