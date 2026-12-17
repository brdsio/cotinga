import type { ReactNode } from "react"

export type MetricItem = {
  label: string
  value: ReactNode
  detail?: ReactNode
}

/** One block of the summary strip: label, value and an optional detail line. */
export function Metric({ label, value, detail }: MetricItem) {
  return (
    <div className="min-w-0">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="mt-2 font-heading text-[1.65rem] leading-tight font-medium tracking-tight tabular-nums">
        {value}
      </dd>
      {detail ? (
        <dd className="mt-1 text-sm text-muted-foreground tabular-nums">
          {detail}
        </dd>
      ) : null}
    </div>
  )
}

/** The summary strip (`dl`) of the wallet pages, without cards. */
export function MetricGrid({ metrics }: { metrics: MetricItem[] }) {
  return (
    <dl className="grid min-w-0 grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
      {metrics.map((metric) => (
        <Metric key={metric.label} {...metric} />
      ))}
    </dl>
  )
}
