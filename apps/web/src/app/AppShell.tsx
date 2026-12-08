import { LoaderCircle } from "lucide-react";
import { useId, useState } from "react";
import { Outlet, useNavigation } from "react-router";

import { AppHeader } from "./AppHeader";
import { AppSidebar } from "./AppSidebar";
import { focusRing } from "./focusRing";
import { MAIN_CONTENT_ID } from "./mainContent";

// Shared application shell (UI Design Specification §4): skip link, header,
// desktop sidebar and the single main landmark with the routed content.
export function AppShell() {
  const [sidebarExpanded, setSidebarExpanded] = useState(true);
  const sidebarId = useId();
  const navigation = useNavigation();
  const isLoading = navigation.state !== "idle";

  return (
    <div className="flex min-h-dvh flex-col bg-background font-sans text-foreground">
      <a
        href={`#${MAIN_CONTENT_ID}`}
        className={`sr-only rounded-md bg-surface-elevated px-3 py-2 text-sm font-medium text-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 ${focusRing}`}
      >
        Skip to main content
      </a>
      <AppHeader
        sidebarId={sidebarId}
        sidebarExpanded={sidebarExpanded}
        onToggleSidebar={() => {
          setSidebarExpanded((expanded) => !expanded);
        }}
      />
      <div className="flex flex-1">
        <AppSidebar id={sidebarId} collapsed={!sidebarExpanded} />
        <main
          id={MAIN_CONTENT_ID}
          tabIndex={-1}
          className="min-w-0 flex-1 px-4 py-6 outline-none lg:px-8"
        >
          <div
            role="status"
            className={
              isLoading
                ? "mb-4 flex items-center gap-2 text-sm text-muted-foreground"
                : "sr-only"
            }
          >
            {isLoading ? (
              <>
                <LoaderCircle
                  aria-hidden="true"
                  className="size-4 animate-spin text-primary"
                />
                Loading…
              </>
            ) : null}
          </div>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
