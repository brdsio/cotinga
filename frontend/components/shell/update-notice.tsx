"use client"

import { useState } from "react"
import { ArrowUpCircle, Check, Copy } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@/components/ui/sidebar"
import type { AppVersion } from "@/lib/api"
import { historyDate } from "@/lib/investments/history"

/** What to run in the project folder to update, by how Cotinga runs. */
export function updateCommand(docker: boolean) {
  return docker
    ? "git pull\ndocker compose up --build -d"
    : "git pull\ncd backend && uv sync\ncd ../frontend && npm install"
}

/** The menu's notice of a newer release, above the user menu.
 *  Nothing when the running version is the latest or nothing is known. */
export function UpdateNotice({ version }: { version: AppVersion | null }) {
  const [open, setOpen] = useState(false)
  const [copied, setCopied] = useState(false)
  const update = version?.update
  if (!version || !update) return null
  const label = `Nova versão: ${update.version}`
  const command = updateCommand(version.docker)

  async function copy() {
    try {
      await navigator.clipboard.writeText(command)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  return (
    <>
      <SidebarMenu>
        <SidebarMenuItem>
          <SidebarMenuButton
            tooltip={label}
            onClick={() => {
              setCopied(false)
              setOpen(true)
            }}
          >
            <ArrowUpCircle />
            <span>{label}</span>
          </SidebarMenuButton>
        </SidebarMenuItem>
      </SidebarMenu>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Versão {update.version} disponível</DialogTitle>
            <DialogDescription>
              Você usa a versão {version.version}. A {update.version} saiu em{" "}
              {historyDate(update.published_on)}.
            </DialogDescription>
          </DialogHeader>
          <div className="grid min-w-0 gap-2">
            <p>Para atualizar, rode na pasta do Cotinga:</p>
            <div className="flex min-w-0 items-start gap-2 rounded-lg border px-3 py-2">
              <pre className="min-w-0 flex-1 overflow-x-auto font-mono text-sm">
                {command}
              </pre>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label={copied ? "Comando copiado" : "Copiar comando"}
                onClick={() => void copy()}
              >
                {copied ? <Check /> : <Copy />}
              </Button>
            </div>
            <p className="text-sm text-muted-foreground" aria-live="polite">
              {version.docker ? "" : "Depois, reinicie o npm run dev. "}
              As migrações do banco rodam sozinhas quando o backend sobe.
            </p>
          </div>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>
              Fechar
            </DialogClose>
            <Button
              render={<a href={update.url} target="_blank" rel="noreferrer" />}
              nativeButton={false}
            >
              Ver o que mudou
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
