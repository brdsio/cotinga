import { Skeleton } from "@/components/ui/skeleton"

function Block({ className }: { className: string }) {
  return <Skeleton className={`motion-reduce:animate-none ${className}`} />
}

export default function LoadingEvolution() {
  return (
    <div role="status" className="mx-auto grid w-full max-w-6xl min-w-0 gap-8">
      <span className="sr-only">Carregando a evolução da carteira</span>
      <div className="mb-2 flex flex-wrap items-start justify-between gap-4">
        <div className="grid gap-2">
          <Block className="h-8 w-32" />
          <Block className="h-4 w-80 max-w-full" />
        </div>
        <Block className="h-8 w-64" />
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
        <div className="flex items-center justify-between gap-3">
          <Block className="h-7 w-16" />
          <Block className="h-8 w-32" />
        </div>
        <Block className="h-64 w-full sm:h-80" />
        <Block className="h-4 w-56" />
      </div>
      <div className="grid gap-8 md:grid-cols-2 md:gap-6">
        {Array.from({ length: 4 }, (_, index) => (
          <div key={index} className="grid gap-3">
            <Block className="h-7 w-40" />
            <Block className="h-56 w-full" />
          </div>
        ))}
      </div>
      <div className="grid gap-4">
        <Block className="h-6 w-48" />
        <Block className="h-48 w-full" />
      </div>
    </div>
  )
}
