import Link from "next/link"

import { BrandMark } from "@/components/shell/brand-mark"
import { ThemeToggle } from "@/components/shell/theme-toggle"

export default function AuthLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <main className="relative flex flex-1 items-center justify-center bg-muted p-6">
      <div className="absolute top-4 right-4">
        <ThemeToggle />
      </div>
      <div className="flex w-full max-w-sm flex-col gap-6">
        <Link
          href="/"
          className="flex items-center gap-2 self-center font-heading text-xl font-semibold"
        >
          <BrandMark className="size-7 text-primary" />
          Cotinga
        </Link>
        {children}
      </div>
    </main>
  )
}
