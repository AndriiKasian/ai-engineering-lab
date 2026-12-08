import { CircleAlert } from "lucide-react";

// Inner boundary: catches render and loader errors of route content and
// renders inside the shell, so the header and navigation stay available. It
// shows a generic message only: error details never reach the page.
export function RouteErrorBoundary() {
  return (
    <div className="mx-auto max-w-5xl">
      <div className="flex items-center gap-2">
        <CircleAlert aria-hidden="true" className="size-6 text-destructive" />
        <h1 className="text-2xl font-semibold tracking-tight">
          Something went wrong
        </h1>
      </div>
      <p className="mt-2 text-sm text-muted-foreground">
        The page could not be displayed.
      </p>
    </div>
  );
}
