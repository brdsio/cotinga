"use client"

import Link from "next/link"
import { FormEvent, useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { apiErrorMessage } from "@/lib/api-error"
import { apiResult } from "@/lib/client"
import { errorProps, focusField } from "@/lib/shared/field-errors"

type AuthFormProps = {
  mode: "login" | "register"
}

export function AuthForm({ mode }: AuthFormProps) {
  const isRegister = mode === "register"
  const [submitting, setSubmitting] = useState(false)
  // The message and the field it is about, when it is about one.
  const [error, setError] = useState<{
    message: string
    field?: "name" | "email" | "password"
  } | null>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting) return
    setError(null)

    const form = new FormData(event.currentTarget)
    const name = String(form.get("name") ?? "")
      .trim()
      .replace(/\s+/g, " ")
    const email = String(form.get("email") ?? "").trim()
    const password = String(form.get("password") ?? "")

    if (isRegister && name.length < 2) {
      setError({
        message: "Informe seu nome com pelo menos 2 caracteres.",
        field: "name",
      })
      focusField("name")
      return
    }
    if (password.length < (isRegister ? 8 : 1)) {
      setError({
        message: "A senha deve ter pelo menos 8 caracteres.",
        field: "password",
      })
      focusField("password")
      return
    }

    setSubmitting(true)
    try {
      const response = await apiResult(
        isRegister ? "/api/auth/register" : "/api/auth/login",
        {
          method: "POST",
          body: {
            ...(isRegister ? { name } : {}),
            email,
            password,
          },
        }
      )

      if (!response.ok) {
        const field =
          response.status === 409
            ? "email"
            : response.status === 401
              ? "password"
              : undefined
        setError({
          message: apiErrorMessage(
            response.body,
            response.status === 422
              ? "Revise os dados informados e tente novamente."
              : "Não foi possível concluir. Tente novamente."
          ),
          field,
        })
        if (field) focusField(field)
        return
      }

      // Navigate after the browser has processed Set-Cookie on the response.
      // A document navigation also avoids racing the first authenticated RSC
      // request against cookie persistence in the client router.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- intentional, see above
      window.location.assign("/")
    } catch {
      setError({
        message: "Não foi possível conectar ao Cotinga. Tente novamente.",
      })
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Card>
      <CardHeader className="text-center">
        <CardTitle className="text-xl">
          <h1>{isRegister ? "Crie sua conta" : "Bem-vindo de volta"}</h1>
        </CardTitle>
        <CardDescription>
          {isRegister
            ? "Comece com o portfólio Pessoal e organize do seu jeito."
            : "Entre para acompanhar seus investimentos."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid gap-5" onSubmit={handleSubmit}>
          {isRegister ? (
            <div className="grid gap-2">
              <Label htmlFor="name">Nome</Label>
              <Input
                id="name"
                name="name"
                autoComplete="name"
                minLength={2}
                maxLength={120}
                required
                disabled={submitting}
                {...errorProps(error?.field === "name", "auth-error")}
              />
            </div>
          ) : null}
          <div className="grid gap-2">
            <Label htmlFor="email">E-mail</Label>
            <Input
              id="email"
              name="email"
              type="email"
              inputMode="email"
              autoComplete="email"
              placeholder="voce@exemplo.com"
              maxLength={320}
              required
              disabled={submitting}
              {...errorProps(error?.field === "email", "auth-error")}
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="password">Senha</Label>
            <Input
              id="password"
              name="password"
              type="password"
              autoComplete={isRegister ? "new-password" : "current-password"}
              minLength={isRegister ? 8 : 1}
              maxLength={128}
              required
              disabled={submitting}
              {...errorProps(
                error?.field === "password",
                "auth-error",
                isRegister ? "password-hint" : undefined
              )}
            />
            {isRegister ? (
              <p id="password-hint" className="text-sm text-muted-foreground">
                Use pelo menos 8 caracteres.
              </p>
            ) : null}
          </div>
          {error ? (
            <p
              id="auth-error"
              role="alert"
              className="text-sm text-destructive"
            >
              {error.message}
            </p>
          ) : null}
          <Button type="submit" className="w-full" disabled={submitting}>
            {submitting
              ? isRegister
                ? "Criando conta…"
                : "Entrando…"
              : isRegister
                ? "Criar conta"
                : "Entrar"}
          </Button>
          <p className="text-center text-sm text-muted-foreground">
            {isRegister ? "Já tem uma conta?" : "Ainda não tem uma conta?"}{" "}
            <Link
              href={isRegister ? "/login" : "/register"}
              className="text-foreground underline underline-offset-4"
            >
              {isRegister ? "Entrar" : "Cadastre-se"}
            </Link>
          </p>
        </form>
      </CardContent>
    </Card>
  )
}
