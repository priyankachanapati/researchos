"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BookMarked, FolderKanban, LayoutDashboard, Plus, Settings, Stamp } from "lucide-react";
import { Wordmark } from "@/components/brand/logo";
import { Button } from "@/components/ui/button";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  useSidebar,
} from "@/components/ui/sidebar";
import { useSummary } from "@/lib/queries";

const NAV = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard, match: (p: string) => p === "/dashboard" },
  {
    href: "/projects",
    label: "Projects",
    icon: FolderKanban,
    match: (p: string) => p.startsWith("/projects") && p !== "/projects/new",
  },
  { href: "/approvals", label: "Approvals", icon: Stamp, match: (p: string) => p.startsWith("/approvals") },
  { href: "/knowledge", label: "Knowledge base", icon: BookMarked, match: (p: string) => p.startsWith("/knowledge") },
] as const;

export function AppSidebar() {
  const pathname = usePathname();
  const summary = useSummary();
  const { isMobile, setOpenMobile } = useSidebar();
  // On phones the sidebar is a drawer: close it once the user picks a destination.
  const closeOnMobile = () => {
    if (isMobile) setOpenMobile(false);
  };
  const total = summary.data?.total_projects;
  const pending = summary.data?.pending_approvals;

  return (
    <Sidebar collapsible="icon" variant="inset">
      <SidebarHeader className="gap-3">
        <Link href="/dashboard" onClick={closeOnMobile} className="flex h-8 items-center px-1.5 group-data-[collapsible=icon]:px-0">
          <Wordmark className="text-[0.95rem] group-data-[collapsible=icon]:[&>span:last-child]:hidden" />
        </Link>
        <Button asChild className="justify-start group-data-[collapsible=icon]:size-8 group-data-[collapsible=icon]:p-0">
          <Link href="/projects/new" aria-label="New research project" onClick={closeOnMobile}>
            <Plus />
            <span className="group-data-[collapsible=icon]:hidden">New research project</span>
          </Link>
        </Button>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>Workspace</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {NAV.map((item) => (
                <SidebarMenuItem key={item.href}>
                  <SidebarMenuButton asChild isActive={item.match(pathname)} tooltip={item.label}>
                    <Link href={item.href} onClick={closeOnMobile}>
                      <item.icon />
                      <span>{item.label}</span>
                    </Link>
                  </SidebarMenuButton>
                  {item.href === "/projects" && total !== undefined && (
                    <SidebarMenuBadge className="tabular">{total}</SidebarMenuBadge>
                  )}
                  {item.href === "/approvals" && pending !== undefined && pending > 0 && (
                    <SidebarMenuBadge className="tabular text-warning" aria-label={`${pending} pending`}>
                      {pending}
                    </SidebarMenuBadge>
                  )}
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton asChild isActive={pathname.startsWith("/settings")} tooltip="Settings">
              <Link href="/settings" onClick={closeOnMobile}>
                <Settings />
                <span>Settings</span>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
