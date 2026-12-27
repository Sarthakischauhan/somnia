import { cookies } from "next/headers";

import { AppSidebar } from "@/components/app-sidebar";
import { DashboardHeaderTitle, DashboardMainFrame } from "@/components/dashboard-shell";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { signOut } from "@/lib/auth-actions";
import { isSampleMode } from "@/lib/reviews/session";
import { getSupabaseConfig } from "@/lib/supabase/config";
import { requireSession } from "@/lib/supabase/session";

export const dynamic = "force-dynamic";

export default async function DashboardLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const samplePreview = isSampleMode() && !getSupabaseConfig();
  const user = samplePreview ? { email: "robin (sample)" } : (await requireSession()).user;
  const sidebarOpen = (await cookies()).get("sidebar_state")?.value !== "false";

  return (
    <TooltipProvider>
      <SidebarProvider defaultOpen={sidebarOpen} className="h-svh overflow-hidden">
        <AppSidebar />
        <SidebarInset className="h-svh min-w-0 overflow-hidden">
          <header className="flex h-12 shrink-0 items-center gap-2 border-b px-4">
            <SidebarTrigger className="-ml-1" />
            <Separator orientation="vertical" className="mr-2 data-[orientation=vertical]:h-4" />
            <DashboardHeaderTitle />
            <form action={signOut} className="ml-auto flex min-w-0 items-center gap-3">
              <span className="hidden truncate text-xs text-muted-foreground sm:block">{user.email}</span>
              <Button size="sm" variant="outline" type="submit">Sign out</Button>
            </form>
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto">
            <DashboardMainFrame>{children}</DashboardMainFrame>
          </div>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  );
}
