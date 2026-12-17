"use client"

import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { useEffect, useState } from "react"
import { useTheme } from "next-themes"
import {
  BriefcaseBusiness,
  Building2,
  ChartLine,
  ChartPie,
  ChevronsUpDown,
  CircleDollarSign,
  LogOut,
  Monitor,
  Moon,
  ReceiptText,
  Settings,
  ShieldCheck,
  Sun,
  Wallet,
} from "lucide-react"

import { BrandMark } from "@/components/shell/brand-mark"
import { UpdateNotice } from "@/components/shell/update-notice"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarRail,
} from "@/components/ui/sidebar"
import { useInvestmentNavigation } from "@/components/shell/investment-navigation"
import type { AppVersion, NavigationFlags, User } from "@/lib/api"
import { isDetailPath } from "@/lib/asset-routes"
import { closedPositionsHref } from "@/lib/investments/context"
import { MOVEMENTS_CHANGED } from "@/lib/investments/movements-events"
import { initials } from "@/lib/utils"
import { useMounted } from "@/hooks/use-mounted"
import { apiResult } from "@/lib/client"

const manageNav = [
  { title: "Portfólios", href: "/portfolios", icon: BriefcaseBusiness },
  {
    title: "Plataformas",
    href: "/investment-platforms",
    icon: Building2,
  },
]

const taxNav = [
  { title: "DARF", href: "/taxes" },
  { title: "Declaração", href: "/taxes/annual" },
]

/** The item being viewed, in bold and for assistive technology: "page" on
 *  its own address, "true" on a page under it (an investment's details). */
const activeItem = (active: boolean, exact = true) => ({
  isActive: active,
  "aria-current": active ? (exact ? ("page" as const) : true) : undefined,
})

type AppSidebarProps = React.ComponentProps<typeof Sidebar> & {
  user: User
  /** From the server, with the page: the menu starts complete. */
  navigation: NavigationFlags
  /** From the server too: the notice of a newer release, when there is one. */
  version: AppVersion | null
}

export function AppSidebar({
  user,
  navigation,
  version,
  ...props
}: AppSidebarProps) {
  const pathname = usePathname()
  const router = useRouter()
  const { theme, setTheme } = useTheme()
  const mounted = useMounted()
  const [loggingOut, setLoggingOut] = useState(false)
  const [logoutError, setLogoutError] = useState(false)
  const { scope, wallet } = useInvestmentNavigation()
  // The tax pages publish their year in the breadcrumb; the menu keeps it when
  // moving between "DARF" and "Declaração". The portfolio comes along from
  // any page, as in the wallet's lists.
  const taxQuery = new URLSearchParams()
  if (pathname.startsWith("/taxes") && wallet)
    taxQuery.set("year", wallet.selected)
  if (scope.portfolioId) taxQuery.set("portfolio_id", String(scope.portfolioId))
  const taxSuffix = taxQuery.size ? `?${taxQuery}` : ""
  // "Evolução" and "Imposto de renda" only appear once some movement has been
  // recorded; the DARF, under "Imposto de renda", once a B3 trade has (the
  // rest is taxed at source and only goes to the annual return).
  // Checked on every navigation and after every operation (they happen in
  // dialogs that keep the URL), so the first operation shows them right away.
  const [hasMovements, setHasMovements] = useState(navigation.movements)
  const [hasTrades, setHasTrades] = useState(navigation.trades)
  // "Em carteira" and "Encerrados" only split "Investimentos" once some
  // position has been closed, so a sale that closes one shows them right away.
  const [hasClosed, setHasClosed] = useState(navigation.closed)
  // "Garantias" once some private fixed income has been recorded.
  const [hasCredit, setHasCredit] = useState(navigation.credit)
  useEffect(() => {
    let active = true
    const check = (url: string, set: (exists: boolean) => void) =>
      apiResult<{ exists?: unknown }>(url)
        .then(({ ok, body }) => {
          if (ok && active && typeof body?.exists === "boolean")
            set(body.exists)
        })
        .catch(() => {})
    const refresh = () => {
      void check("/api/positions/closed/exists", setHasClosed)
      void check("/api/movements/exists", setHasMovements)
      void check("/api/movements/exists?listed=true", setHasTrades)
      void check("/api/movements/exists?credit=true", setHasCredit)
    }
    refresh()
    window.addEventListener(MOVEMENTS_CHANGED, refresh)
    return () => {
      active = false
      window.removeEventListener(MOVEMENTS_CHANGED, refresh)
    }
  }, [pathname])
  const showTaxNav = hasMovements || pathname.startsWith("/taxes")
  // "DARF" and "Declaração" only split "Imposto de renda" with a B3 trade:
  // never a subitem alone. Without one, the item is the annual return.
  const showDarf = hasTrades || pathname === "/taxes"
  // The wallet's lists keep the portfolio being viewed.
  const query = scope.portfolioId ? `?portfolio_id=${scope.portfolioId}` : ""
  // Which list is being viewed; an investment counts under the list it was
  // opened from, and importing notes under the investments in the wallet.
  const section =
    pathname === "/investments" || pathname === "/investments/import"
      ? "open"
      : pathname === "/investments/closed"
        ? "closed"
        : isDetailPath(pathname)
          ? scope.section
          : null
  const showInvestmentsNav = hasClosed || section === "closed"

  async function logout() {
    setLoggingOut(true)
    setLogoutError(false)
    try {
      const response = await apiResult("/api/auth/logout", {
        method: "POST",
        body: {},
      })
      if (!response.ok) {
        setLogoutError(true)
        return
      }
      router.replace("/login")
      router.refresh()
    } catch {
      setLogoutError(true)
    } finally {
      setLoggingOut(false)
    }
  }

  return (
    <Sidebar collapsible="icon" {...props}>
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" render={<Link href="/" />}>
              <div className="flex aspect-square size-8 shrink-0 items-center justify-center">
                <BrandMark compact className="size-7!" />
              </div>
              <div className="grid flex-1 text-left text-sm leading-tight">
                <span className="truncate font-heading text-base font-semibold">
                  Cotinga
                </span>
                <span className="truncate text-sm text-muted-foreground">
                  Investimentos pessoais
                </span>
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent role="navigation" aria-label="Menu principal">
        <SidebarGroup>
          <SidebarGroupLabel>Carteira</SidebarGroupLabel>
          <SidebarMenu aria-label="Carteira">
            <SidebarMenuItem>
              <SidebarMenuButton
                render={<Link href={`/investments${query}`} />}
                {...activeItem(
                  !showInvestmentsNav && section !== null,
                  pathname === "/investments"
                )}
                tooltip="Investimentos"
              >
                <Wallet />
                <span>Investimentos</span>
              </SidebarMenuButton>
              {showInvestmentsNav ? (
                <SidebarMenuSub>
                  <SidebarMenuSubItem>
                    <SidebarMenuSubButton
                      render={<Link href={`/investments${query}`} />}
                      {...activeItem(
                        section === "open",
                        pathname === "/investments"
                      )}
                    >
                      <span>Em carteira</span>
                    </SidebarMenuSubButton>
                  </SidebarMenuSubItem>
                  <SidebarMenuSubItem>
                    <SidebarMenuSubButton
                      render={
                        <Link href={closedPositionsHref(scope.portfolioId)} />
                      }
                      {...activeItem(
                        section === "closed",
                        pathname === "/investments/closed"
                      )}
                    >
                      <span>Encerrados</span>
                    </SidebarMenuSubButton>
                  </SidebarMenuSubItem>
                </SidebarMenuSub>
              ) : null}
            </SidebarMenuItem>
            {hasMovements || pathname === "/evolution" ? (
              <SidebarMenuItem>
                <SidebarMenuButton
                  render={<Link href={`/evolution${query}`} />}
                  {...activeItem(pathname === "/evolution")}
                  tooltip="Evolução"
                >
                  <ChartLine />
                  <span>Evolução</span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            ) : null}
            {hasMovements || pathname === "/allocation" ? (
              <SidebarMenuItem>
                <SidebarMenuButton
                  render={<Link href={`/allocation${query}`} />}
                  {...activeItem(pathname === "/allocation")}
                  tooltip="Alocação"
                >
                  <ChartPie />
                  <span>Alocação</span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            ) : null}
            {hasMovements || pathname === "/liquidity" ? (
              <SidebarMenuItem>
                <SidebarMenuButton
                  render={<Link href={`/liquidity${query}`} />}
                  {...activeItem(pathname === "/liquidity")}
                  tooltip="Liquidez"
                >
                  <CircleDollarSign />
                  <span>Liquidez</span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            ) : null}
            {hasCredit || pathname === "/guarantees" ? (
              <SidebarMenuItem>
                <SidebarMenuButton
                  render={<Link href={`/guarantees${query}`} />}
                  {...activeItem(pathname === "/guarantees")}
                  tooltip="Garantias"
                >
                  <ShieldCheck />
                  <span>Garantias</span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            ) : null}
          </SidebarMenu>
        </SidebarGroup>
        {showTaxNav ? (
          <SidebarGroup>
            <SidebarGroupLabel>Impostos</SidebarGroupLabel>
            <SidebarMenu aria-label="Impostos">
              <SidebarMenuItem>
                <SidebarMenuButton
                  render={
                    <Link
                      href={`${showDarf ? "/taxes" : "/taxes/annual"}${taxSuffix}`}
                    />
                  }
                  {...activeItem(!showDarf && pathname.startsWith("/taxes"))}
                  tooltip="Imposto de renda"
                >
                  <ReceiptText />
                  <span>Imposto de renda</span>
                </SidebarMenuButton>
                {showDarf ? (
                  <SidebarMenuSub>
                    {taxNav.map((item) => (
                      <SidebarMenuSubItem key={item.href}>
                        <SidebarMenuSubButton
                          render={<Link href={`${item.href}${taxSuffix}`} />}
                          {...activeItem(pathname === item.href)}
                        >
                          <span>{item.title}</span>
                        </SidebarMenuSubButton>
                      </SidebarMenuSubItem>
                    ))}
                  </SidebarMenuSub>
                ) : null}
              </SidebarMenuItem>
            </SidebarMenu>
          </SidebarGroup>
        ) : null}
        <SidebarGroup>
          <SidebarGroupLabel>Gerenciar</SidebarGroupLabel>
          <SidebarMenu aria-label="Gerenciar">
            {manageNav.map(({ title, href, icon: Icon }) => (
              <SidebarMenuItem key={href}>
                <SidebarMenuButton
                  render={<Link href={href} />}
                  {...activeItem(pathname === href)}
                  tooltip={title}
                >
                  <Icon />
                  <span>{title}</span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter>
        {logoutError ? (
          <p className="px-2 text-sm text-destructive" role="alert">
            Não foi possível sair. Tente novamente.
          </p>
        ) : null}
        <UpdateNotice version={version} />
        <SidebarMenu>
          <SidebarMenuItem>
            <DropdownMenu>
              <DropdownMenuTrigger render={<SidebarMenuButton size="lg" />}>
                <span className="sr-only">Menu da conta:</span>
                <Avatar aria-hidden="true" className="size-8 rounded-lg">
                  <AvatarFallback className="rounded-lg">
                    {initials(user.name)}
                  </AvatarFallback>
                </Avatar>
                <div className="grid flex-1 text-left text-sm leading-tight">
                  <span className="truncate font-semibold">{user.name}</span>
                  <span className="truncate text-sm">{user.email}</span>
                </div>
                <ChevronsUpDown className="ml-auto size-4" />
              </DropdownMenuTrigger>
              <DropdownMenuContent
                side="top"
                align="start"
                sideOffset={8}
                className="min-w-64 p-2"
              >
                <DropdownMenuItem
                  render={<Link href="/settings" />}
                  className="min-w-0 gap-2 rounded-lg px-1 py-1.5"
                >
                  <Avatar aria-hidden="true" className="size-9 rounded-lg">
                    <AvatarFallback className="rounded-lg">
                      {initials(user.name)}
                    </AvatarFallback>
                  </Avatar>
                  <div className="grid min-w-0 flex-1 text-left text-sm leading-tight">
                    <span className="truncate font-medium">{user.name}</span>
                    <span className="truncate text-sm text-muted-foreground">
                      {user.email}
                    </span>
                  </div>
                  <Settings className="size-4 shrink-0 text-muted-foreground" />
                  <span className="sr-only">Abrir configurações da conta</span>
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <div className="flex items-center gap-2 px-1.5 py-1">
                  <span className="flex-1 text-sm">Tema</span>
                  {/* Items of the menu: the arrow keys reach them. */}
                  <DropdownMenuRadioGroup
                    aria-label="Tema"
                    value={mounted ? theme : undefined}
                    onValueChange={(value) => setTheme(String(value))}
                    className="flex rounded-lg border p-0.5"
                  >
                    {[
                      {
                        value: "system",
                        label: "Usar tema do sistema",
                        icon: Monitor,
                      },
                      { value: "light", label: "Usar tema claro", icon: Sun },
                      { value: "dark", label: "Usar tema escuro", icon: Moon },
                    ].map(({ value, label, icon: Icon }) => (
                      <DropdownMenuRadioItem
                        key={value}
                        value={value}
                        aria-label={label}
                        className="size-7 justify-center p-0 text-muted-foreground *:data-[slot=dropdown-menu-radio-item-indicator]:hidden data-checked:bg-muted data-checked:text-foreground"
                      >
                        <Icon className="size-3.5" />
                      </DropdownMenuRadioItem>
                    ))}
                  </DropdownMenuRadioGroup>
                </div>
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  disabled={loggingOut}
                  onClick={() => void logout()}
                  className="py-1.5"
                >
                  <LogOut /> {loggingOut ? "Saindo…" : "Sair"}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
