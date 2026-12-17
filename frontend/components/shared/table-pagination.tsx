import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
} from "lucide-react"

import { Button } from "@/components/ui/button"

/** "Página 2 de 5" and its four buttons. `label` names the table it pages. */
export function TablePagination({
  label,
  page,
  pages,
  onPage,
}: {
  label: string
  /** From zero. */
  page: number
  pages: number
  onPage: (page: number) => void
}) {
  const last = pages - 1
  return (
    <>
      <span role="status">
        Página {page + 1} de {pages}
      </span>
      <nav aria-label={`Paginação: ${label}`} className="flex gap-1">
        {[
          { label: "Primeira página", icon: ChevronsLeft, target: 0 },
          { label: "Página anterior", icon: ChevronLeft, target: page - 1 },
          { label: "Próxima página", icon: ChevronRight, target: page + 1 },
          { label: "Última página", icon: ChevronsRight, target: last },
        ].map(({ label, icon: Icon, target }, index) => (
          <Button
            key={label}
            type="button"
            variant="outline"
            size="icon"
            aria-label={label}
            disabled={index < 2 ? page === 0 : page === last}
            onClick={() => onPage(target)}
          >
            <Icon aria-hidden="true" />
          </Button>
        ))}
      </nav>
    </>
  )
}
