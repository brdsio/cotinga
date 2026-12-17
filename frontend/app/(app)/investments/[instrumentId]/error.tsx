"use client"
import Link from "next/link"
import { PageHeader } from "@/components/shared/page-header"
import { Button } from "@/components/ui/button"

export default function InvestmentError({ retry }: { retry: () => void }) {
  return (
    <div className="mx-auto grid w-full max-w-6xl gap-4">
      <PageHeader title="Não foi possível carregar o investimento" />
      <p role="alert" className="text-sm text-muted-foreground">
        Tente novamente para consultar a posição e o histórico.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button onClick={retry}>Tentar novamente</Button>
        <Button
          nativeButton={false}
          variant="outline"
          render={<Link href="/investments" />}
        >
          Voltar para os investimentos
        </Button>
      </div>
    </div>
  )
}
