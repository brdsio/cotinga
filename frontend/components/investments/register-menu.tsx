"use client"

import Link from "next/link"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import type { CorporateKind, FundProduct } from "@/lib/api"

export function RegisterMenu({
  importHref,
  onManual,
  onFund,
  onBond,
  onBank,
  onCorporate,
  children,
}: {
  importHref: string
  onManual: () => void
  /** Funds, pension plans and Tesouro Direto have forms of their own. */
  onFund: (product: FundProduct) => void
  onBond: () => void
  onBank: () => void
  onCorporate: (kind: CorporateKind) => void
  children: React.ReactNode
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button />}>{children}</DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        className="w-auto min-w-(--anchor-width)"
      >
        <DropdownMenuGroup>
          <DropdownMenuLabel>Bolsa</DropdownMenuLabel>
          <DropdownMenuItem onClick={onManual}>
            Operação na bolsa
          </DropdownMenuItem>
          <DropdownMenuItem render={<Link href={importHref} />}>
            Importar notas de corretagem
          </DropdownMenuItem>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuLabel>Fundos</DropdownMenuLabel>
          <DropdownMenuItem onClick={() => onFund("fund")}>
            Fundo de investimento
          </DropdownMenuItem>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuLabel>Previdência</DropdownMenuLabel>
          <DropdownMenuItem onClick={() => onFund("pension")}>
            PGBL e VGBL
          </DropdownMenuItem>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuLabel>Renda fixa</DropdownMenuLabel>
          <DropdownMenuItem onClick={onBond}>Tesouro Direto</DropdownMenuItem>
          <DropdownMenuItem onClick={onBank}>
            CDB, LCI, LCA e outras emissões bancárias
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => onCorporate("debenture")}>
            Debênture
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => onCorporate("securitized")}>
            CRI e CRA
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
