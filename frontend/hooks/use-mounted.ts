import { useSyncExternalStore } from "react"

/** true só depois da hidratação: o tema salvo só existe no navegador. */
export function useMounted() {
  return useSyncExternalStore(
    () => () => {},
    () => true,
    () => false
  )
}
