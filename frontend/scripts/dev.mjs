import { spawn } from "node:child_process"
import { fileURLToPath } from "node:url"
import path from "node:path"

const frontendDirectory = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  ".."
)
const backendDirectory = path.resolve(frontendDirectory, "../backend")
const nextExecutable = path.join(
  frontendDirectory,
  "node_modules/next/dist/bin/next"
)
const uvExecutable = process.platform === "win32" ? "uv.exe" : "uv"
const nextArguments = process.argv.slice(2)
const hasExplicitPort = nextArguments.some(
  (argument) => argument === "-p" || argument === "--port"
)

const hasExplicitHost = nextArguments.some(
  (argument) => argument === "-H" || argument === "--hostname"
)

function start(command, args, cwd) {
  return spawn(command, args, {
    cwd,
    env: process.env,
    stdio: "inherit",
  })
}

const backend = start(
  uvExecutable,
  [
    "run",
    "uvicorn",
    "app.main:create_app",
    "--factory",
    "--reload",
    "--reload-dir",
    "app",
    "--port",
    "8000",
    "--forwarded-allow-ips=127.0.0.1",
  ],
  backendDirectory
)

const frontend = start(
  process.execPath,
  [
    nextExecutable,
    "dev",
    ...(hasExplicitPort ? [] : ["--port", "3000"]),
    // Local only by default; pass --hostname to expose it on the network.
    ...(hasExplicitHost ? [] : ["--hostname", "127.0.0.1"]),
    ...nextArguments,
  ],
  frontendDirectory
)

const processes = [backend, frontend]
let stopping = false

if (process.platform === "win32") {
  // Signal handlers below do not run when this process is killed outright;
  // the reaper then closes the children (see dev-reaper.mjs).
  spawn(
    process.execPath,
    [
      path.join(frontendDirectory, "scripts/dev-reaper.mjs"),
      String(process.pid),
      ...processes.map((child) => String(child.pid)),
    ],
    { detached: true, stdio: "ignore", windowsHide: true }
  ).unref()
}

function stop(exitCode) {
  if (stopping) return
  stopping = true

  for (const child of processes) {
    if (child.exitCode !== null || child.pid === undefined) continue
    if (process.platform === "win32") {
      const killer = spawn(
        "taskkill",
        ["/pid", String(child.pid), "/T", "/F"],
        { stdio: "ignore" }
      )
      killer.on("error", () => child.kill("SIGTERM"))
    } else {
      child.kill("SIGTERM")
    }
  }

  setTimeout(() => {
    for (const child of processes) {
      if (child.exitCode === null) child.kill("SIGKILL")
    }
    process.exit(exitCode)
  }, 2_000)
}

for (const [name, child] of [
  ["backend", backend],
  ["frontend", frontend],
]) {
  child.on("error", (error) => {
    console.error(`Não foi possível iniciar o ${name}: ${error.message}`)
    stop(1)
  })
  child.on("exit", (code, signal) => {
    if (stopping) return
    if (signal) console.error(`${name} foi encerrado pelo sinal ${signal}.`)
    stop(code ?? 1)
  })
}

process.on("SIGINT", () => stop(0))
process.on("SIGTERM", () => stop(0))
// Closing the terminal window on Windows.
process.on("SIGHUP", () => stop(0))
