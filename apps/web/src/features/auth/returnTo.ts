// Validation of post-login return destinations (Task 2.4.2, Architecture §6.2).
//
// The destination travels through the SDK's login transaction (`appState`) and
// comes back after the redirect. Only an internal path of this application is
// accepted; anything else — another origin, a protocol-relative URL, a
// backslash or control character, a non-string — falls back to the Workspace.
// The rules apply to the value and again to its normalized path. Query and
// fragment are dropped, so callback parameters are never restored.

export const DEFAULT_RETURN_TO = "/workspace";

// ASCII control characters (C0 and DEL).
// eslint-disable-next-line no-control-regex -- matching them is the purpose.
const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f]/;

/** Return a safe internal path for `value`, or the Workspace. */
export function safeReturnTo(value: unknown): string {
  if (
    typeof value !== "string" ||
    !value.startsWith("/") ||
    value.startsWith("//") ||
    value.includes("\\") ||
    CONTROL_CHARACTERS.test(value)
  ) {
    return DEFAULT_RETURN_TO;
  }
  const origin = window.location.origin;
  let url: URL;
  try {
    url = new URL(value, origin);
  } catch {
    return DEFAULT_RETURN_TO;
  }
  // Checked again after normalization: dot segments can turn an accepted
  // value into a protocol-relative path (for example "/a/..//host").
  if (url.origin !== origin || url.pathname.startsWith("//")) {
    return DEFAULT_RETURN_TO;
  }
  return url.pathname;
}
