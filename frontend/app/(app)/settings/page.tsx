import type { Metadata } from "next"
import { AccountSettings } from "@/components/account/account-settings"
import { getCurrentUser } from "@/lib/api"

export const metadata: Metadata = { title: "Configurações" }

export default async function SettingsPage() {
  const user = await getCurrentUser()

  return (
    <div className="mx-auto w-full max-w-6xl">
      <div className="w-full max-w-4xl">
        <AccountSettings user={user} />
      </div>
    </div>
  )
}
