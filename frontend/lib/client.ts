/** The API as the browser calls it, from client components.
 *
 * Every call goes to `/api/...` on the Next.js origin (a rewrite forwards it
 * to FastAPI), never caches, sends JSON and, on a write, the CSRF token the
 * session cookie came with. Server components use `lib/api.ts` instead: it
 * reads the cookies with `next/headers`.
 */
import { apiErrorMessage } from "@/lib/api-error"
import { csrfToken } from "@/lib/csrf"

export type ApiMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE"

export type ApiQuery =
  URLSearchParams | Record<string, string | number | boolean | null | undefined>

export type ApiRequest = {
  method?: ApiMethod
  /** Appended to the path; null and undefined values are left out. */
  query?: ApiQuery
  /** JSON-encoded. A write without one sends no body. */
  body?: unknown
  signal?: AbortSignal
  /** The message of an `ApiError` when the server sends no `detail`. */
  fallback?: string
}

/** What the server answered, parsed. HTTP errors do not throw here. */
export type ApiResult<T> = {
  ok: boolean
  status: number
  /** The JSON body, or null when there is none (or it is not JSON). */
  body: T | null
}

/** A response the server refused: its status and `detail`, when a message. */
export class ApiError extends Error {
  readonly status: number
  readonly body: unknown

  constructor(status: number, body: unknown, fallback: string) {
    super(apiErrorMessage(body, fallback))
    this.name = "ApiError"
    this.status = status
    this.body = body
  }
}

const DEFAULT_FALLBACK = "Não foi possível concluir a operação."

function withQuery(path: string, query: ApiQuery | undefined) {
  if (!query) return path
  const params =
    query instanceof URLSearchParams
      ? query
      : new URLSearchParams(
          Object.entries(query).flatMap(([key, value]) =>
            value == null ? [] : [[key, String(value)]]
          )
        )
  const text = params.toString()
  return text ? `${path}${path.includes("?") ? "&" : "?"}${text}` : path
}

/** The server's answer with its status; the body parsed when it is JSON.
 * For the callers that read the body of a refusal too (a hint under the
 * field), or that treat 404 as "gone". Network failures still throw. */
export async function apiResult<T>(
  path: string,
  request: ApiRequest = {}
): Promise<ApiResult<T>> {
  const method = request.method ?? "GET"
  const headers: Record<string, string> = {}
  if (method !== "GET") {
    headers["Content-Type"] = "application/json"
    // Login and registration run before there is a token to send.
    const token = csrfToken()
    if (token) headers["X-CSRF-Token"] = token
  }
  const response = await fetch(withQuery(path, request.query), {
    method,
    cache: "no-store",
    headers,
    body: request.body === undefined ? undefined : JSON.stringify(request.body),
    signal: request.signal,
  })
  const body = (await response.json().catch(() => null)) as T | null
  return { ok: response.ok, status: response.status, body }
}

/** The parsed body of a successful answer; an `ApiError` otherwise. */
export async function api<T = unknown>(
  path: string,
  request: ApiRequest = {}
): Promise<T> {
  const result = await apiResult<T>(path, request)
  if (!result.ok)
    throw new ApiError(
      result.status,
      result.body,
      request.fallback ?? DEFAULT_FALLBACK
    )
  return result.body as T
}
