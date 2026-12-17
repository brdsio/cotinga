import { cookies } from "next/headers"
import { AppSidebar } from "@/components/shell/app-sidebar"
import { SiteHeader } from "@/components/shell/site-header"
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar"
import { getAppVersion, getCurrentUser, getNavigationFlags } from "@/lib/api"
import { HIDDEN_VALUES_COOKIE } from "@/lib/shell/hidden-values"
import { HiddenValuesProvider } from "@/components/shell/hidden-values"
import { InvestmentNavigationProvider } from "@/components/shell/investment-navigation"
import { Toaster } from "@/components/ui/toast"

export default async function AppLayout({
  children,
}: {
  children: React.ReactNode
}) {
  // The menu's items come with the page, so it does not grow after loading.
  const [user, navigation, version] = await Promise.all([
    getCurrentUser(),
    getNavigationFlags(),
    getAppVersion(),
  ])
  const hiddenValues =
    (await cookies()).get(HIDDEN_VALUES_COOKIE)?.value === "1"

  return (
    <Toaster>
      <HiddenValuesProvider initialHidden={hiddenValues}>
        <SidebarProvider>
          <InvestmentNavigationProvider>
            <a
              href="#main-content"
              className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-background focus:p-3 focus:ring-2 focus:ring-ring"
            >
              Pular para o conteúdo principal
            </a>
            <AppSidebar
              user={user}
              navigation={navigation}
              version={version}
              variant="inset"
            />
            <SidebarInset>
              <SiteHeader />
              <div
                id="main-content"
                tabIndex={-1}
                className="flex min-w-0 flex-1 flex-col gap-6 p-4 outline-none md:p-6"
              >
                {children}
              </div>
            </SidebarInset>
          </InvestmentNavigationProvider>
        </SidebarProvider>
      </HiddenValuesProvider>
    </Toaster>
  )
}
