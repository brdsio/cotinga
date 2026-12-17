import Link from "next/link"
import { PageHeader } from "@/components/shared/page-header"
import { Button } from "@/components/ui/button"

export default function InvestmentNotFound() {
  return (
    <div className="mx-auto grid w-full max-w-6xl gap-4">
      <PageHeader
        title="Investimento não encontrado"
        description="Este investimento não está disponível neste portfólio ou plataforma."
      />
      <Button
        className="w-fit"
        nativeButton={false}
        variant="outline"
        render={<Link href="/investments" />}
      >
        Voltar para os investimentos
      </Button>
    </div>
  )
}
