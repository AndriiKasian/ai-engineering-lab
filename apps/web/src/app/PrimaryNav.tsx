import {
  FlaskConical,
  Library,
  type LucideIcon,
  MessagesSquare,
  Telescope,
} from "lucide-react";
import { NavLink } from "react-router";

import { cn } from "@/shared/lib/utils";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/shared/ui/tooltip";

import { focusRing } from "./focusRing";

interface NavEntry {
  label: string;
  icon: LucideIcon;
  /** Route of an implemented section; absent while the section is not built. */
  to?: string;
}

// Exactly four primary destinations (UI Design Specification §4). Sections that
// are not implemented yet have no route and are shown as unavailable.
const entries: readonly NavEntry[] = [
  { label: "Workspace", icon: MessagesSquare, to: "/workspace" },
  { label: "Documents & Collections", icon: Library },
  { label: "Agent Research", icon: Telescope },
  { label: "Evaluations", icon: FlaskConical },
];

interface PrimaryNavProps {
  /** Icon-only presentation; labels stay available to assistive technology. */
  collapsed: boolean;
  /** Called when an available destination is chosen (closes the drawer). */
  onNavigate?: () => void;
}

const entryBase =
  "relative flex min-h-10 items-center gap-3 rounded-md px-3 py-2 text-sm";

export function PrimaryNav({ collapsed, onNavigate }: PrimaryNavProps) {
  // Labels wrap instead of truncating, so every destination name stays fully
  // readable, also with its "Coming soon" indication.
  const labelClass = collapsed ? "sr-only" : "min-w-0 flex-1 leading-snug";

  return (
    <TooltipProvider>
      <nav aria-label="Primary">
        <ul className="flex flex-col gap-1">
          {entries.map(({ label, icon: Icon, to }) => {
            const entry =
              to === undefined ? (
                // Not implemented yet: no href, not focusable, no click behavior.
                <span
                  role="link"
                  aria-disabled="true"
                  className={cn(
                    entryBase,
                    "cursor-not-allowed text-muted-foreground",
                    collapsed && "justify-center px-0",
                  )}
                >
                  <Icon aria-hidden="true" className="size-4 shrink-0" />
                  {/* The indication sits under the name, so that the name
                      keeps the full width of the entry. */}
                  <span
                    className={
                      collapsed
                        ? "sr-only"
                        : "flex min-w-0 flex-1 flex-col items-start gap-1"
                    }
                  >
                    <span className="leading-snug">{label}</span>{" "}
                    <span
                      className={
                        collapsed
                          ? undefined
                          : "rounded-sm border border-border px-1.5 py-0.5 text-xs leading-none"
                      }
                    >
                      Coming soon
                    </span>
                  </span>
                </span>
              ) : (
                <NavLink
                  to={to}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      entryBase,
                      focusRing,
                      collapsed && "justify-center px-0",
                      isActive
                        ? "bg-surface-elevated font-medium text-foreground before:absolute before:inset-y-2 before:left-0 before:w-1 before:rounded-full before:bg-primary"
                        : "text-muted-foreground hover:bg-surface hover:text-foreground",
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <Icon
                        aria-hidden="true"
                        className={cn(
                          "size-4 shrink-0",
                          isActive && "text-primary-text",
                        )}
                      />
                      <span className={labelClass}>{label}</span>
                    </>
                  )}
                </NavLink>
              );

            return (
              <li key={label}>
                {collapsed ? (
                  // Icon-only: a tooltip shows the name to sighted pointer and
                  // keyboard users. The wrapper is the trigger because Radix
                  // Slot cannot merge NavLink's function className; focus
                  // events bubble to it from the link. The accessible name
                  // still comes from the visually hidden label.
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <div>{entry}</div>
                    </TooltipTrigger>
                    <TooltipContent side="right" sideOffset={8}>
                      {to === undefined ? `${label} — Coming soon` : label}
                    </TooltipContent>
                  </Tooltip>
                ) : (
                  entry
                )}
              </li>
            );
          })}
        </ul>
      </nav>
    </TooltipProvider>
  );
}
