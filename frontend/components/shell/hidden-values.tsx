"use client"

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
} from "react"
import { Eye, EyeOff } from "lucide-react"

import { Button } from "@/components/ui/button"
import { HIDDEN_VALUES_COOKIE } from "@/lib/shell/hidden-values"
import {
  FULL_DIGITS,
  hiddenMoney,
  investmentChange,
  investmentMoney,
  investmentPercent,
} from "@/lib/investments/format"

const HiddenValuesContext = createContext<{
  hidden: boolean
  setHidden: (hidden: boolean) => void
}>({ hidden: false, setHidden: () => {} })

export function HiddenValuesProvider({
  initialHidden,
  children,
}: {
  initialHidden: boolean
  children: React.ReactNode
}) {
  const [hidden, setHiddenState] = useState(initialHidden)
  const setHidden = useCallback((next: boolean) => {
    setHiddenState(next)
    document.cookie = next
      ? `${HIDDEN_VALUES_COOKIE}=1; path=/; max-age=31536000; samesite=lax`
      : `${HIDDEN_VALUES_COOKIE}=; path=/; max-age=0; samesite=lax`
  }, [])
  const value = useMemo(() => ({ hidden, setHidden }), [hidden, setHidden])
  return (
    <HiddenValuesContext.Provider value={value}>
      {children}
    </HiddenValuesContext.Provider>
  )
}

export function useHiddenValues() {
  return useContext(HiddenValuesContext).hidden
}

/**
 * The money formatters of `lib/investment-format`, with the same signatures,
 * that hide the amounts while the investor asks for it. Percentages and
 * quantities stay visible: they say how the portfolio went, not its size.
 */
export function useMoney(): {
  investmentMoney: typeof investmentMoney
  investmentChange: typeof investmentChange
} {
  const hidden = useHiddenValues()
  return useMemo(
    () =>
      hidden
        ? {
            investmentMoney: (value, currency) =>
              value == null ? "Não confirmado" : hiddenMoney(currency),
            investmentChange: (
              amount,
              ratio,
              currency,
              digits = FULL_DIGITS
            ) =>
              amount == null
                ? "Indisponível"
                : ratio == null
                  ? hiddenMoney(currency)
                  : `${hiddenMoney(currency)} (${investmentPercent(ratio, digits)})`,
          }
        : { investmentMoney, investmentChange },
    [hidden]
  )
}

/** The eye in the header that hides and shows the amounts across the app. */
export function HiddenValuesToggle({ className }: { className?: string }) {
  const { hidden, setHidden } = useContext(HiddenValuesContext)
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      className={className}
      aria-pressed={hidden}
      aria-label={hidden ? "Mostrar valores" : "Ocultar valores"}
      title={hidden ? "Mostrar valores" : "Ocultar valores"}
      onClick={() => setHidden(!hidden)}
    >
      {hidden ? <EyeOff /> : <Eye />}
    </Button>
  )
}
