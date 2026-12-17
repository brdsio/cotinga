import type { Metadata } from "next"
import { IBM_Plex_Mono, IBM_Plex_Sans, Source_Serif_4 } from "next/font/google"
import "./globals.css"
import { cn } from "@/lib/utils"
import { ThemeProvider } from "@/components/shell/theme-provider"
import { TooltipProvider } from "@/components/ui/tooltip"

const plexSans = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-sans",
})
const sourceSerif = Source_Serif_4({
  subsets: ["latin"],
  variable: "--font-serif",
})
const plexMono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  variable: "--font-mono",
})

export const metadata: Metadata = {
  // Each page names itself: it is what the tab, the history and a screen
  // reader say on arriving.
  title: { default: "Cotinga", template: "%s · Cotinga" },
  description: "Acompanhamento de investimentos pessoais",
  // For an agent in the browser: how to fill the forms by an address. No
  // screen shows it.
  alternates: {
    types: {
      "text/plain": [{ url: "/llms.txt", title: "Instruções para agentes" }],
    },
  },
}

export default function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <html
      lang="pt-BR"
      suppressHydrationWarning
      className={cn(
        "h-full font-sans antialiased",
        plexSans.variable,
        sourceSerif.variable,
        plexMono.variable
      )}
    >
      <body className="flex min-h-full flex-col">
        <ThemeProvider>
          <TooltipProvider>{children}</TooltipProvider>
        </ThemeProvider>
      </body>
    </html>
  )
}
