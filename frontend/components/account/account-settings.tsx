"use client"

import { FormEvent, useState } from "react"
import { useRouter } from "next/navigation"

import { PageHeader } from "@/components/shared/page-header"
import { ThemeSelect } from "@/components/shell/theme-toggle"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import type { User } from "@/lib/api"
import { initials } from "@/lib/utils"
import { apiErrorMessage } from "@/lib/api-error"
import { apiResult } from "@/lib/client"
import { errorProps, focusField } from "@/lib/shared/field-errors"
import { useViewParam } from "@/hooks/use-view-param"

const VIEWS = ["profile", "security", "preferences"] as const
type PasswordField = "current-password" | "new-password" | "confirmation"

export function AccountSettings({ user }: { user: User }) {
  const router = useRouter()
  const [view, setView] = useViewParam(VIEWS)
  const [name, setName] = useState(user.name)
  const [email, setEmail] = useState(user.email)
  const [profilePending, setProfilePending] = useState(false)
  const [profileError, setProfileError] = useState<string | null>(null)
  const [profileSuccess, setProfileSuccess] = useState(false)
  const [passwordPending, setPasswordPending] = useState(false)
  // The message and the field it is about, when it is about one.
  const [passwordError, setPasswordError] = useState<{
    message: string
    field?: PasswordField
  } | null>(null)
  const [passwordSuccess, setPasswordSuccess] = useState(false)

  const cleanedName = name.trim()
  const cleanedEmail = email.trim()
  const profileChanged =
    cleanedName !== user.name || cleanedEmail !== user.email

  function discardProfileChanges() {
    setName(user.name)
    setEmail(user.email)
    setProfileError(null)
    setProfileSuccess(false)
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (profilePending || !profileChanged || cleanedName.length < 2) return
    setProfilePending(true)
    setProfileError(null)
    setProfileSuccess(false)
    try {
      const response = await apiResult("/api/auth/me", {
        method: "PATCH",
        body: { name: cleanedName, email: cleanedEmail },
      })
      if (!response.ok) {
        setProfileError(
          apiErrorMessage(
            response.body,
            "Não foi possível atualizar seus dados."
          )
        )
        return
      }
      const saved = response.body as User
      setName(saved.name)
      setEmail(saved.email)
      setProfileSuccess(true)
      router.refresh()
    } catch {
      setProfileError("Não foi possível conectar ao Cotinga.")
    } finally {
      setProfilePending(false)
    }
  }

  function refusePassword(message: string, field?: PasswordField) {
    setPasswordError({ message, field })
    if (field) focusField(field)
  }

  async function savePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (passwordPending) return
    const element = event.currentTarget
    const form = new FormData(element)
    const currentPassword = String(form.get("currentPassword") ?? "")
    const newPassword = String(form.get("newPassword") ?? "")
    const confirmation = String(form.get("confirmation") ?? "")
    setPasswordError(null)
    setPasswordSuccess(false)
    if (newPassword.length < 8) {
      refusePassword(
        "A nova senha deve ter pelo menos 8 caracteres.",
        "new-password"
      )
      return
    }
    if (newPassword !== confirmation) {
      refusePassword(
        "A confirmação não corresponde à nova senha.",
        "confirmation"
      )
      return
    }
    setPasswordPending(true)
    try {
      const response = await apiResult("/api/auth/password", {
        method: "PATCH",
        body: {
          current_password: currentPassword,
          new_password: newPassword,
        },
      })
      if (!response.ok) {
        refusePassword(
          apiErrorMessage(
            response.body,
            "Não foi possível atualizar sua senha."
          ),
          response.status === 400 ? "current-password" : undefined
        )
        return
      }
      element.reset()
      setPasswordSuccess(true)
    } catch {
      refusePassword("Não foi possível conectar ao Cotinga.")
    } finally {
      setPasswordPending(false)
    }
  }

  return (
    <div className="grid gap-8">
      <PageHeader
        title="Configurações"
        description="Gerencie sua conta e preferências."
      />

      <Tabs
        value={view}
        onValueChange={(next) => setView(next as (typeof VIEWS)[number])}
        className="gap-8"
      >
        <TabsList aria-label="Seções das configurações">
          <TabsTrigger value="profile">Perfil</TabsTrigger>
          <TabsTrigger value="security">Segurança</TabsTrigger>
          <TabsTrigger value="preferences">Preferências</TabsTrigger>
        </TabsList>

        <TabsContent value="profile">
          <section className="grid gap-8">
            <header className="grid gap-1">
              <h2 className="text-lg font-medium">Perfil</h2>
              <p className="text-sm text-muted-foreground">
                Estes dados identificam você no Cotinga.
              </p>
            </header>

            <div className="flex items-center gap-4">
              <Avatar aria-hidden="true" className="size-14">
                <AvatarFallback>{initials(user.name)}</AvatarFallback>
              </Avatar>
              <div className="grid gap-0.5">
                <p className="font-medium">{user.name}</p>
                <p className="text-sm text-muted-foreground">{user.email}</p>
              </div>
            </div>

            <form className="grid gap-6" onSubmit={saveProfile}>
              <div className="grid gap-4 md:grid-cols-2">
                <div className="grid gap-2">
                  <Label htmlFor="name">Nome</Label>
                  <Input
                    id="name"
                    name="name"
                    value={name}
                    minLength={2}
                    maxLength={120}
                    required
                    autoComplete="name"
                    onChange={(event) => {
                      setName(event.target.value)
                      setProfileError(null)
                      setProfileSuccess(false)
                    }}
                  />
                </div>
                <div className="grid gap-2">
                  <Label htmlFor="email">E-mail</Label>
                  <Input
                    id="email"
                    name="email"
                    type="email"
                    value={email}
                    maxLength={320}
                    required
                    autoComplete="email"
                    onChange={(event) => {
                      setEmail(event.target.value)
                      setProfileError(null)
                      setProfileSuccess(false)
                    }}
                  />
                </div>
              </div>
              {profileError ? (
                <p className="text-sm text-destructive" role="alert">
                  {profileError}
                </p>
              ) : null}
              <p
                className={
                  profileSuccess ? "text-sm text-muted-foreground" : "sr-only"
                }
                role="status"
              >
                {profileSuccess ? "Dados atualizados." : ""}
              </p>
              <div className="flex justify-end gap-2 border-t pt-6">
                <Button
                  type="button"
                  variant="outline"
                  disabled={profilePending || !profileChanged}
                  onClick={discardProfileChanges}
                >
                  Descartar
                </Button>
                <Button
                  type="submit"
                  disabled={
                    profilePending || !profileChanged || cleanedName.length < 2
                  }
                >
                  {profilePending ? "Salvando…" : "Salvar alterações"}
                </Button>
              </div>
            </form>
          </section>
        </TabsContent>

        <TabsContent value="security">
          <section className="grid gap-8">
            <header className="grid gap-1">
              <h2 className="text-lg font-medium">Senha</h2>
              <p className="text-sm text-muted-foreground">
                Confirme sua senha atual antes de escolher uma nova.
              </p>
            </header>
            <form className="grid gap-6" onSubmit={savePassword}>
              <div className="grid gap-4 md:grid-cols-2">
                <div className="grid gap-2 md:col-span-2">
                  <Label htmlFor="current-password">Senha atual</Label>
                  <Input
                    id="current-password"
                    name="currentPassword"
                    type="password"
                    required
                    autoComplete="current-password"
                    {...errorProps(
                      passwordError?.field === "current-password",
                      "password-error"
                    )}
                    maxLength={128}
                  />
                </div>
                <div className="grid gap-2">
                  <Label htmlFor="new-password">Nova senha</Label>
                  <Input
                    id="new-password"
                    name="newPassword"
                    type="password"
                    required
                    minLength={8}
                    maxLength={128}
                    autoComplete="new-password"
                    {...errorProps(
                      passwordError?.field === "new-password",
                      "password-error",
                      "password-hint"
                    )}
                  />
                  <p
                    id="password-hint"
                    className="text-sm text-muted-foreground"
                  >
                    Use pelo menos 8 caracteres.
                  </p>
                </div>
                <div className="grid content-start gap-2">
                  <Label htmlFor="confirmation">Confirmar nova senha</Label>
                  <Input
                    id="confirmation"
                    name="confirmation"
                    type="password"
                    required
                    minLength={8}
                    maxLength={128}
                    autoComplete="new-password"
                    {...errorProps(
                      passwordError?.field === "confirmation",
                      "password-error"
                    )}
                  />
                </div>
              </div>
              {passwordError ? (
                <p
                  id="password-error"
                  className="text-sm text-destructive"
                  role="alert"
                >
                  {passwordError.message}
                </p>
              ) : null}
              <p
                className={
                  passwordSuccess ? "text-sm text-muted-foreground" : "sr-only"
                }
                role="status"
              >
                {passwordSuccess ? "Senha atualizada." : ""}
              </p>
              <div className="flex justify-end border-t pt-6">
                <Button type="submit" disabled={passwordPending}>
                  {passwordPending ? "Atualizando…" : "Atualizar senha"}
                </Button>
              </div>
            </form>
          </section>
        </TabsContent>

        <TabsContent value="preferences">
          <section className="grid gap-8">
            <header className="grid gap-1">
              <h2 className="text-lg font-medium">Aparência</h2>
              <p className="text-sm text-muted-foreground">
                Escolha como o Cotinga aparece neste dispositivo.
              </p>
            </header>
            <div className="grid max-w-sm gap-2">
              <Label htmlFor="theme">Tema</Label>
              <ThemeSelect id="theme" />
            </div>
          </section>
        </TabsContent>
      </Tabs>
    </div>
  )
}
