"use client"

import { Toast } from "@base-ui/react/toast"
import { X } from "lucide-react"
import { cn } from "cn"

function ToastList() {
  const { toasts } = Toast.useToastManager()
  return toasts.map((toast) => (
    <Toast.Root
      key={toast.id}
      toast={toast}
      className={cn(
        "relative grid gap-1 rounded-lg bg-popover p-4 pr-10 text-sm text-popover-foreground shadow-lg ring-1 ring-dialog-border",
        "data-ending-style:animate-out data-ending-style:fade-out-0 data-starting-style:animate-in data-starting-style:fade-in-0 motion-reduce:animate-none"
      )}
    >
      <Toast.Title className="font-medium" />
      <Toast.Description className="text-muted-foreground" />
      {toast.actionProps ? (
        <Toast.Action className="w-fit text-left text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring" />
      ) : null}
      <Toast.Close
        aria-label="Fechar aviso"
        className="absolute top-3 right-3 rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
      >
        <X aria-hidden="true" className="size-4" />
      </Toast.Close>
    </Toast.Root>
  ))
}

/** Toasts for the whole app: short confirmations with an optional action. */
function Toaster({ children }: { children: React.ReactNode }) {
  return (
    <Toast.Provider>
      {children}
      <Toast.Portal>
        <Toast.Viewport className="fixed right-4 bottom-4 z-60 flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2 outline-none">
          <ToastList />
        </Toast.Viewport>
      </Toast.Portal>
    </Toast.Provider>
  )
}

const useToast = Toast.useToastManager

export { Toaster, useToast }
