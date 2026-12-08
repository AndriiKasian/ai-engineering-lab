import { MessagesSquare } from "lucide-react";

// Minimal Workspace route with an honest empty state; replaced by the
// workspace feature.
export function WorkspacePage() {
  return (
    <div className="mx-auto max-w-5xl">
      <h1 className="text-2xl font-semibold tracking-tight">Workspace</h1>
      <div className="mt-6 flex flex-col items-center rounded-xl border border-border bg-surface px-6 py-12 text-center">
        <MessagesSquare aria-hidden="true" className="size-8 text-primary" />
        <p className="mt-4 font-medium">No conversations yet</p>
        <p className="mt-1 text-sm text-muted-foreground">
          Conversations will appear here once chat is available.
        </p>
      </div>
    </div>
  );
}
