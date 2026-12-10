import { describe, expect, it } from "vitest";

import { safeReturnTo } from "./returnTo";

describe("safeReturnTo", () => {
  it.each([
    ["/workspace", "/workspace"],
    ["/workspace?code=abc&state=xyz#top", "/workspace"],
    ["/no/such/page", "/no/such/page"],
    ["/a/../workspace", "/workspace"],
    // Encoded slashes stay one internal path segment.
    ["/%2F%2Fattacker.example", "/%2F%2Fattacker.example"],
  ])("accepts the internal path %j as %j", (value, expected) => {
    expect(safeReturnTo(value)).toBe(expected);
  });

  it.each([
    "https://attacker.example/",
    "//attacker.example/path",
    "/\\attacker.example",
    "\\\\attacker.example",
    "javascript:alert(1)",
    // Dot segments that normalize to a protocol-relative path.
    "/.//attacker.example",
    "/a/..//attacker.example",
    "/%2e%2e//attacker.example",
    "/workspace/..//attacker.example",
    "/./\t/attacker.example",
    "workspace",
    "",
    "/work\nspace",
    "/work\u0000space",
    undefined,
    null,
    42,
    { pathname: "/workspace" },
  ])("rejects %j", (value) => {
    expect(safeReturnTo(value)).toBe("/workspace");
  });
});
