import { Menu } from "lucide-react";
import { useEffect, useState } from "react";

import { cn } from "@/shared/lib/utils";
import { Button } from "@/shared/ui/button";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/shared/ui/sheet";

import { headerButton } from "./headerButton";
import { PrimaryNav } from "./PrimaryNav";

// The media condition of Tailwind's default lg breakpoint, from which the
// desktop sidebar is shown and this drawer's trigger is hidden. It is evaluated
// with matchMedia, so it is in rem exactly like the CSS and follows the same
// root font size; a pixel comparison with innerWidth could disagree with it.
const DESKTOP_MEDIA_QUERY = "(width >= 64rem)";

// Navigation drawer for narrow viewports. The trigger is always rendered and
// hidden by CSS from the lg breakpoint on.
export function MobileNavigation() {
  const [open, setOpen] = useState(false);

  // Only breakpoint detection in JavaScript: when the viewport reaches the lg
  // breakpoint while the drawer is open, close it so that no invisible
  // overlay, scroll lock or focus trap stays behind. Skipped where matchMedia
  // does not exist (jsdom): there is no viewport to synchronize with.
  useEffect(() => {
    if (!open || typeof window.matchMedia !== "function") {
      return;
    }
    const desktop = window.matchMedia(DESKTOP_MEDIA_QUERY);
    const closeOnDesktop = () => {
      if (desktop.matches) {
        setOpen(false);
      }
    };
    desktop.addEventListener("change", closeOnDesktop);
    return () => {
      desktop.removeEventListener("change", closeOnDesktop);
    };
  }, [open]);

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Open navigation"
          className={cn(headerButton, "lg:hidden")}
        >
          <Menu aria-hidden="true" />
        </Button>
      </SheetTrigger>
      <SheetContent
        side="left"
        aria-describedby={undefined}
        className="w-72 gap-0 border-border bg-sidebar text-foreground"
      >
        <SheetHeader className="border-b border-border">
          <SheetTitle>Navigation</SheetTitle>
        </SheetHeader>
        <div className="overflow-y-auto p-3">
          <PrimaryNav
            collapsed={false}
            onNavigate={() => {
              setOpen(false);
            }}
          />
        </div>
      </SheetContent>
    </Sheet>
  );
}
