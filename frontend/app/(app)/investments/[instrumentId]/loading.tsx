import { Skeleton } from "@/components/ui/skeleton"

function Block({ className }: { className: string }) {
  return <Skeleton className={`motion-reduce:animate-none ${className}`} />
}

export default function LoadingInvestment() {
  return (
    <div role="status" className="mx-auto grid w-full max-w-6xl min-w-0 gap-8">
      <span className="sr-only">Carregando investimento e histórico</span>
      <div className="mb-2 flex items-start justify-between gap-4">
        <Block className="h-8 w-28" />
        <Block className="h-8 w-40" />
      </div>
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 4 }, (_, index) => (
          <div key={index} className="grid gap-2">
            <Block className="h-4 w-24" />
            <Block className="h-8 w-36" />
            <Block className="h-4 w-32" />
          </div>
        ))}
      </div>
      <div className="grid gap-3">
        <Block className="h-8 w-64" />
        <Block className="h-64 w-full sm:h-72" />
        <Block className="h-4 w-40" />
      </div>
      <div className="grid gap-4">
        <Block className="h-6 w-24" />
        <div className="grid gap-3">
          {Array.from({ length: 3 }, (_, index) => (
            <Block key={index} className="h-12 w-full" />
          ))}
        </div>
      </div>
    </div>
  )
}
