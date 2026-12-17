"use client"

import { ThemeProvider as NextThemesProvider } from "next-themes"

export const THEMES = [
  { value: "light", label: "Claro" },
  { value: "dark", label: "Escuro" },
  { value: "system", label: "Sistema" },
]

// next-themes draws an inline script that sets the theme before the first
// paint. It runs from the server's HTML; a script React creates in the
// browser never runs, and React 19 logs "Encountered a script tag" for it.
// In the browser it goes as a data block, which React leaves alone (the
// script carries suppressHydrationWarning, so the type may differ).
const scriptProps =
  typeof window === "undefined" ? undefined : { type: "application/json" }

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  return (
    <NextThemesProvider
      attribute="class"
      defaultTheme="light"
      enableSystem
      disableTransitionOnChange
      scriptProps={scriptProps}
    >
      {children}
    </NextThemesProvider>
  )
}
