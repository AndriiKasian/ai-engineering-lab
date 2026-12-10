import { MAIN_CONTENT_ID } from "./mainContent";

// Shown instead of the application when its build configuration is missing or
// invalid (Task 2.4.1). Like the root error boundary, it shows a generic
// message only; the bootstrap logs the names of the invalid variables, never
// their values.
export function ConfigurationErrorPage() {
  return (
    <main
      id={MAIN_CONTENT_ID}
      className="flex min-h-dvh flex-col items-center justify-center gap-2 bg-background px-4 text-center font-sans text-foreground"
    >
      <h1 className="text-2xl font-semibold tracking-tight">
        Application not configured
      </h1>
      <p className="text-sm text-muted-foreground">
        The application cannot start because its configuration is incomplete.
      </p>
    </main>
  );
}
