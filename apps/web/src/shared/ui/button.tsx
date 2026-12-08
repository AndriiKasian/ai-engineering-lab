// Generic shadcn/ui primitive, vendored for Task 1.4.3 (prerequisites).
// Source: `shadcn@4.24.1 add button --dry-run --view`, style new-york (registry
// new-york-v4), 2026-12-07. Registry content SHA-256:
// 79dd6f75f8136394442202d6b8b922fb269eaad0a5dba579397c9d5b41f893bb
// Local changes: `cn` imported from @/shared/lib/utils instead of the "cn"
// npm package; Prettier formatting, one documented lint exception. Colors use
// the approved tokens (UI Design Specification §3.1) instead of the undefined
// shadcn names (primary-foreground, secondary, accent-foreground): filled
// primary on --primary-strong, outline boundary in --input, link text in
// --primary-text, hover on --surface-elevated, destructive label in
// --background, a solid --ring focus indicator. The `dark:` variants are
// removed because the application is dark only while Tailwind's `dark:`
// follows the operating system's color scheme.
// shadcn/ui is MIT licensed, Copyright (c) 2023 shadcn; full notice:
// public/licenses/shadcn-ui.txt

import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/shared/lib/utils";
import { Slot } from "radix-ui";

const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-md text-sm font-medium whitespace-nowrap transition-all outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default: "bg-primary-strong text-foreground hover:bg-primary-strong/90",
        destructive: "bg-destructive text-background hover:bg-destructive/90",
        outline:
          "border border-input bg-background shadow-xs hover:bg-surface-elevated hover:text-foreground",
        secondary:
          "bg-surface-elevated text-foreground hover:bg-surface-elevated/80",
        ghost: "hover:bg-surface-elevated hover:text-foreground",
        link: "text-primary-text underline-offset-4 hover:underline",
      },
      size: {
        default: "h-9 px-4 py-2 has-[>svg]:px-3",
        xs: "h-6 gap-1 rounded-md px-2 text-xs has-[>svg]:px-1.5 [&_svg:not([class*='size-'])]:size-3",
        sm: "h-8 gap-1.5 rounded-md px-3 has-[>svg]:px-2.5",
        lg: "h-10 rounded-md px-6 has-[>svg]:px-4",
        icon: "size-9",
        "icon-xs": "size-6 rounded-md [&_svg:not([class*='size-'])]:size-3",
        "icon-sm": "size-8",
        "icon-lg": "size-10",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
);

function Button({
  className,
  variant = "default",
  size = "default",
  asChild = false,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean;
  }) {
  const Comp = asChild ? Slot.Root : "button";

  return (
    <Comp
      data-slot="button"
      data-variant={variant}
      data-size={size}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  );
}

// shadcn/ui exports the variant helper with the component so that other
// elements can reuse button styles; kept as upstream ships it.
// eslint-disable-next-line react-refresh/only-export-components -- shadcn/ui primitive exports buttonVariants
export { Button, buttonVariants };
