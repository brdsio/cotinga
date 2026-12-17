// Windows has no process groups: when scripts/dev.mjs dies without running its
// own cleanup (terminal closed, process killed), uvicorn and Next keep
// listening on their ports. This detached watcher outlives it and closes the
// children's trees once the parent is gone.
import { spawnSync } from "node:child_process"

const [parent, ...children] = process.argv.slice(2).map(Number)

const alive = (pid) => {
  try {
    process.kill(pid, 0)
    return true
  } catch (error) {
    return error.code === "EPERM"
  }
}

const timer = setInterval(() => {
  if (alive(parent)) return
  clearInterval(timer)
  for (const pid of children.filter(alive))
    spawnSync("taskkill", ["/pid", String(pid), "/T", "/F"], {
      stdio: "ignore",
    })
}, 1_000)
