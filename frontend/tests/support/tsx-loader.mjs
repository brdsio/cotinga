// Compiles the project's TSX components with its own TypeScript, so the tests
// render the real screens. Import it before any `await import()` of a
// component: the hooks only handle this frontend's source; dependencies keep
// their native loader.
import { existsSync, readFileSync } from "node:fs"
import { registerHooks } from "node:module"
import { dirname, resolve } from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"
import ts from "typescript"

/** The frontend's root, for tests that read a source file. */
export const root = resolve(dirname(fileURLToPath(import.meta.url)), "../..")

registerHooks({
  resolve(specifier, context, next) {
    if (specifier === "next/link" || specifier === "next/navigation") {
      return next(`${specifier}.js`, context)
    }
    if (specifier.startsWith("@/")) {
      const base = resolve(root, specifier.slice(2))
      const file = [base, `${base}.ts`, `${base}.tsx`].find(existsSync)
      if (file) return next(pathToFileURL(file).href, context)
    }
    return next(specifier, context)
  },
  load(url, context, next) {
    if (
      url.startsWith(pathToFileURL(root).href) &&
      !url.includes("node_modules") &&
      /\.tsx?$/.test(url)
    ) {
      return {
        format: "module",
        shortCircuit: true,
        source: ts.transpileModule(readFileSync(fileURLToPath(url), "utf8"), {
          compilerOptions: {
            module: ts.ModuleKind.ESNext,
            target: ts.ScriptTarget.ES2022,
            jsx: ts.JsxEmit.ReactJSX,
          },
        }).outputText,
      }
    }
    return next(url, context)
  },
})
