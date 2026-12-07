import { Outlet } from "react-router";

// Minimal root layout: renders the matched child route. The application
// shell (header, navigation, styling) is built in a later Block 1.4 task.
export function RootLayout() {
  return (
    <main>
      <Outlet />
    </main>
  );
}
