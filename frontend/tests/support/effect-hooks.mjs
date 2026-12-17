// Just enough of React's hooks to run a component's effects without a
// browser: refs and effects kept by call order, effects run on each render.
// `runEffectsOf` hands them to one source file; everything else keeps React.
import { registerHooks } from "node:module"

let slots = []
let cursor = 0

globalThis.__effectHooks = {
  useRef(value) {
    return (slots[cursor++] ??= { current: value })
  },
  useEffect(run, deps) {
    const index = cursor++
    const before = slots[index]
    if (before && deps.every((item, i) => Object.is(item, before.deps[i])))
      return
    pending.push({ index, run, deps, clean: before?.clean })
  },
  useSyncExternalStore: (_, snapshot) => snapshot(),
}
let pending = []

/** Render once: every cleanup runs before the new effects, as in React. */
export function render(hook) {
  cursor = 0
  pending = []
  hook()
  const effects = pending
  for (const effect of effects) effect.clean?.()
  for (const { index, run, deps } of effects)
    slots[index] = { deps, clean: run() }
}

export function unmount() {
  for (const slot of slots) slot.clean?.()
  slots = []
}

export function runEffectsOf(file) {
  registerHooks({
    resolve(specifier, context, next) {
      if (specifier === "react" && context.parentURL?.endsWith(file))
        return {
          url: "data:text/javascript,export const { useRef, useEffect, useSyncExternalStore } = globalThis.__effectHooks",
          shortCircuit: true,
        }
      return next(specifier, context)
    },
  })
}
