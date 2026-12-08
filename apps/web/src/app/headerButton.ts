import { focusRing } from "./focusRing";

// Overrides for the shadcn/ui ghost icon button in the header: muted resting
// color and the shell's focus indicator.
export const headerButton = `text-muted-foreground ${focusRing} focus-visible:border-transparent`;
