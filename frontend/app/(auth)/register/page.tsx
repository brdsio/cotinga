import type { Metadata } from "next"
import { AuthForm } from "@/components/account/auth-form"

export const metadata: Metadata = { title: "Criar conta" }

export default function RegisterPage() {
  return <AuthForm mode="register" />
}
