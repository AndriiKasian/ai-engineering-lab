// Catches errors thrown while rendering or loading a route. It shows a generic
// message only: error details never reach the page.
export function RouteErrorBoundary() {
  return (
    <main>
      <h1>Something went wrong</h1>
      <p>The page could not be displayed.</p>
    </main>
  );
}
