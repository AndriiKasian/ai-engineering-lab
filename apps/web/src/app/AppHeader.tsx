import { BrainCircuit, PanelLeftClose, PanelLeftOpen } from "lucide-react";

import { AccountControl } from "@/features/auth";
import { cn } from "@/shared/lib/utils";
import { Button } from "@/shared/ui/button";

import { headerButton } from "./headerButton";
import { MobileNavigation } from "./MobileNavigation";

interface AppHeaderProps {
  sidebarId: string;
  sidebarExpanded: boolean;
  onToggleSidebar: () => void;
}

// The single banner landmark: navigation controls, the one wordmark and the
// account control (Task 2.4.2) at the end.
export function AppHeader({
  sidebarId,
  sidebarExpanded,
  onToggleSidebar,
}: AppHeaderProps) {
  const ToggleIcon = sidebarExpanded ? PanelLeftClose : PanelLeftOpen;

  return (
    <header className="sticky top-0 z-40 flex h-14 shrink-0 items-center gap-2 border-b border-border bg-background px-3 lg:px-4">
      <MobileNavigation />
      <Button
        variant="ghost"
        size="icon"
        aria-label="Toggle sidebar"
        aria-expanded={sidebarExpanded}
        aria-controls={sidebarId}
        onClick={onToggleSidebar}
        className={cn(headerButton, "hidden lg:inline-flex")}
      >
        <ToggleIcon aria-hidden="true" />
      </Button>
      <div className="flex items-center gap-2">
        <BrainCircuit aria-hidden="true" className="size-5 text-primary" />
        <span className="text-sm font-semibold tracking-tight">
          AI Engineering Lab
        </span>
      </div>
      <div className="ml-auto flex items-center">
        <AccountControl />
      </div>
    </header>
  );
}
