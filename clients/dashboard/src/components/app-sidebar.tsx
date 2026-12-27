"use client";

import {
  Brain,
  ChartColumn,
  CheckCircle2,
  Clock,
  Eye,
  FileEdit,
  FolderGit2,
  GitCompareArrows,
  GitMerge,
  GitPullRequest,
  History,
  Inbox,
  Laptop,
  MessageSquareWarning,
  Moon as DreamIcon,
  UserCheck,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { GarmrrDog } from "@/components/reviews/dog";
import { ThemeToggle } from "@/components/theme-toggle";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  SidebarSeparator,
} from "@/components/ui/sidebar";

const SOMNIA_NAV = [
  { href: "/project", label: "Project", icon: FolderGit2 },
  { href: "/memories", label: "Memories", icon: Brain },
  { href: "/conflicts", label: "Conflicts", icon: GitCompareArrows },
  { href: "/dreaming", label: "Dreaming", icon: DreamIcon },
  { href: "/usage", label: "Usage", icon: ChartColumn },
  { href: "/sessions", label: "Session handoffs", icon: History },
  { href: "/devices", label: "Devices", icon: Laptop },
] as const;

const REVIEW_SECTIONS = [
  { id: "review", label: "Needs your review", icon: Eye },
  { id: "returned", label: "Returned to you", icon: MessageSquareWarning },
  { id: "ready", label: "Ready to merge", icon: CheckCircle2 },
  { id: "waiting", label: "Waiting for reviewers", icon: Clock },
  { id: "author", label: "Waiting for author", icon: UserCheck },
  { id: "drafts", label: "Drafts", icon: FileEdit },
  { id: "merged", label: "Recently merged", icon: GitMerge },
] as const;

export function AppSidebar() {
  const pathname = usePathname();
  const isReviews = pathname === "/reviews" || pathname.startsWith("/reviews/");

  const jumpToSection = (sectionId: string) => (event: React.MouseEvent<HTMLAnchorElement>) => {
    if (pathname !== "/reviews") return;
    const target = document.getElementById(sectionId);
    if (!target) return;
    event.preventDefault();
    target.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              size="lg"
              tooltip={isReviews ? "garmrr PR reviews" : "somnia admin"}
              render={<Link href={isReviews ? "/reviews" : "/memories"} />}
            >
              {isReviews ? (
                <GarmrrDog pose="tile" size={32} className="size-8 shrink-0 rounded-md" />
              ) : (
                <div className="flex aspect-square size-8 shrink-0 items-center justify-center rounded-md bg-sidebar-primary text-sm font-semibold text-sidebar-primary-foreground">
                  s
                </div>
              )}
              <div className="grid leading-tight">
                <span className="font-semibold">{isReviews ? "garmrr" : "somnia"}</span>
                <span className="text-xs text-muted-foreground">
                  {isReviews ? "pr reviews" : "admin"}
                </span>
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>

        <div className="grid grid-cols-2 gap-1 rounded-md bg-sidebar-accent/70 p-1 group-data-[collapsible=icon]:hidden">
          <Link
            href="/memories"
            aria-current={!isReviews ? "page" : undefined}
            className={
              !isReviews
                ? "flex items-center justify-center gap-1.5 rounded-sm bg-background px-2 py-1.5 text-xs font-medium text-foreground shadow-xs transition-colors"
                : "flex items-center justify-center gap-1.5 rounded-sm px-2 py-1.5 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground"
            }
          >
            <Brain className="size-3.5" />
            <span>Somnia</span>
          </Link>
          <Link
            href="/reviews"
            aria-current={isReviews ? "page" : undefined}
            className={
              isReviews
                ? "flex items-center justify-center gap-1.5 rounded-sm bg-background px-2 py-1.5 text-xs font-medium text-foreground shadow-xs transition-colors"
                : "flex items-center justify-center gap-1.5 rounded-sm px-2 py-1.5 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground"
            }
          >
            <GitPullRequest className="size-3.5" />
            <span>PRs</span>
          </Link>
        </div>

        <SidebarMenu className="hidden group-data-[collapsible=icon]:flex">
          <SidebarMenuItem>
            <SidebarMenuButton
              tooltip="Switch to Somnia"
              isActive={!isReviews}
              render={<Link href="/memories" />}
            >
              <Brain />
              <span>Somnia</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
          <SidebarMenuItem>
            <SidebarMenuButton
              tooltip="Switch to PR Reviews"
              isActive={isReviews}
              render={<Link href="/reviews" />}
            >
              <GitPullRequest />
              <span>PR Reviews</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarSeparator />

      <SidebarContent>
        {isReviews ? (
          <>
            <SidebarGroup>
              <SidebarGroupLabel>Pull requests</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  <SidebarMenuItem>
                    <SidebarMenuButton
                      tooltip="Review queue"
                      isActive={pathname === "/reviews"}
                      render={<Link href="/reviews" />}
                    >
                      <Inbox />
                      <span>Review queue</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
            <SidebarGroup>
              <SidebarGroupLabel>Sections</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  {REVIEW_SECTIONS.map((section) => (
                    <SidebarMenuItem key={section.id}>
                      <SidebarMenuButton
                        tooltip={section.label}
                        render={
                          <Link
                            href={`/reviews#${section.id}`}
                            onClick={jumpToSection(section.id)}
                          />
                        }
                      >
                        <section.icon />
                        <span>{section.label}</span>
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  ))}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          </>
        ) : (
          <SidebarGroup>
            <SidebarGroupLabel>Navigation</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {SOMNIA_NAV.map((item) => (
                  <SidebarMenuItem key={item.href}>
                    <SidebarMenuButton
                      tooltip={item.label}
                      isActive={pathname === item.href || pathname.startsWith(`${item.href}/`)}
                      render={<Link href={item.href} />}
                    >
                      <item.icon />
                      <span>{item.label}</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        )}
      </SidebarContent>

      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <ThemeToggle />
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
