import { Link } from "react-router";

import { focusRing } from "./focusRing";

export function NotFoundPage() {
  return (
    <div className="mx-auto max-w-5xl">
      <h1 className="text-2xl font-semibold tracking-tight">Page not found</h1>
      <p className="mt-2 text-sm">
        <Link
          to="/workspace"
          className={`rounded-sm text-primary-text underline underline-offset-4 hover:no-underline ${focusRing}`}
        >
          Go to the workspace
        </Link>
      </p>
    </div>
  );
}
