import type { ReactNode } from "react"

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: ReactNode
  description?: ReactNode
  /** The main action and, beside it, the quiet line about work in progress. */
  actions?: ReactNode
}) {
  return (
    <header className="mb-2 flex min-w-0 flex-wrap items-start justify-between gap-4">
      <div className="grid min-w-0 flex-1 basis-64 gap-1">
        <h1 className="min-w-0 text-3xl font-medium tracking-tight text-balance">
          {title}
        </h1>
        {description ? (
          <p className="text-sm text-muted-foreground">{description}</p>
        ) : null}
      </div>
      {actions ? (
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {actions}
        </div>
      ) : null}
    </header>
  )
}
