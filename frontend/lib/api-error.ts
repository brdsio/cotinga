/** The API's `detail` when it is a plain message; otherwise the fallback. */
export function apiErrorMessage(payload: unknown, fallback: string) {
  const detail = (payload as { detail?: unknown } | null | undefined)?.detail
  return typeof detail === "string" ? detail : fallback
}

/** The API's message for a failed response; the fallback when it sends none. */
export async function responseErrorMessage(
  response: Response,
  fallback: string
) {
  return apiErrorMessage(await response.json().catch(() => null), fallback)
}

/** A validation message without Pydantic's "Value error, " prefix. */
export function validationMessage(message: string) {
  return message.replace(/^Value error, /, "")
}
