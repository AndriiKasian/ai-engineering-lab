import { MAIN_CONTENT_ID } from "./mainContent";

// Outer boundary: catches failures of the shell itself (for example a loader
// error on the top-level route) and renders without the shell. It shows a
// generic message only: error details never reach the page.
export function RootErrorBoundary() {
  return (
    <main
      id={MAIN_CONTENT_ID}
      className="flex min-h-dvh flex-col items-center justify-center gap-2 bg-background px-4 text-center font-sans text-foreground"
    >
      <h1 className="text-2xl font-semibold tracking-tight">
        Something went wrong
      </h1>
      <p className="text-sm text-muted-foreground">
        The application could not be displayed.
      </p>
    </main>
  );
}
