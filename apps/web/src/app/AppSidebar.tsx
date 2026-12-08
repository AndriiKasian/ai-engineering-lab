import { cn } from "@/shared/lib/utils";

import { PrimaryNav } from "./PrimaryNav";

interface AppSidebarProps {
  id: string;
  collapsed: boolean;
}

// Desktop sidebar. Always rendered; CSS hides it below the lg breakpoint, where
// the navigation drawer takes over (UI Design Specification §4).
export function AppSidebar({ id, collapsed }: AppSidebarProps) {
  return (
    <div
      id={id}
      data-collapsed={collapsed}
      className={cn(
        "sticky top-14 hidden h-[calc(100dvh-3.5rem)] shrink-0 flex-col overflow-y-auto border-r border-border bg-sidebar p-3 lg:flex",
        collapsed ? "w-16" : "w-64",
      )}
    >
      <PrimaryNav collapsed={collapsed} />
    </div>
  );
}
