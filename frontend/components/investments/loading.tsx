import { Skeleton } from "@/components/ui/skeleton"

export function InvestmentSummarySkeleton() {
  return (
    <section
      role="status"
      aria-busy="true"
      aria-label="Atualizando resumo da posição"
    >
      <span className="sr-only">Atualizando valores da posição</span>
      <dl className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {["Valor atual", "Valor investido", "Resultado", "Proventos"].map(
          (label, index) => (
            <div key={label} className="min-w-0">
              <dt className="text-sm text-muted-foreground">{label}</dt>
              <dd className="mt-2">
                <Skeleton className="h-8 w-36 motion-reduce:animate-none" />
              </dd>
              {index < 3 ? (
                <dd className="mt-1">
                  <Skeleton className="h-5 w-32 motion-reduce:animate-none" />
                </dd>
              ) : null}
            </div>
          )
        )}
      </dl>
    </section>
  )
}

export function InvestmentChartSkeleton() {
  return (
    <div role="status" aria-busy="true" className="grid min-w-0 gap-3">
      <span className="sr-only">Atualizando gráfico do investimento</span>
      <Skeleton className="h-8 w-64 motion-reduce:animate-none" />
      <Skeleton className="h-64 w-full motion-reduce:animate-none sm:h-72" />
      <Skeleton className="h-5 w-40 motion-reduce:animate-none" />
    </div>
  )
}

export function InvestmentTimelineSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div role="status" aria-busy="true" className="divide-y">
      <span className="sr-only">
        Atualizando histórico de operações e proventos
      </span>
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="flex min-w-0 items-center gap-2 py-3">
          <Skeleton className="size-5 shrink-0 motion-reduce:animate-none" />
          <div className="grid min-w-0 flex-1 gap-1">
            <Skeleton className="h-5 w-64 max-w-full motion-reduce:animate-none" />
            <Skeleton className="h-5 w-40 max-w-full motion-reduce:animate-none" />
          </div>
          <Skeleton className="h-5 w-24 shrink-0 motion-reduce:animate-none" />
          <Skeleton className="size-8 shrink-0 motion-reduce:animate-none" />
        </div>
      ))}
    </div>
  )
}
