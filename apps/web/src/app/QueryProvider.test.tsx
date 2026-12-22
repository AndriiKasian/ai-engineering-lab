import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { QueryProvider } from "./QueryProvider";

// The identity is the authentication feature's; the test drives it directly.
const identity = vi.hoisted(() => ({ current: "private:user-a" }));
vi.mock("@/features/auth", () => ({
  useSessionIdentity: () => identity.current,
}));

function mount() {
  const seen: QueryClient[] = [];
  function Probe() {
    seen.push(useQueryClient());
    return null;
  }
  const view = render(
    <QueryProvider>
      <Probe />
    </QueryProvider>,
  );
  const client = () => {
    const last = seen.at(-1);
    if (last === undefined) throw new Error("no client rendered");
    return last;
  };
  const rerender = (next: string) => {
    identity.current = next;
    view.rerender(
      <QueryProvider>
        <Probe />
      </QueryProvider>,
    );
  };
  return { client, rerender, unmount: view.unmount };
}

describe("QueryProvider", () => {
  it("keeps one cache while the identity does not change", () => {
    identity.current = "private:user-a";
    const { client, rerender } = mount();
    const first = client();
    first.setQueryData(["conversations"], ["a"]);

    rerender("private:user-a");

    expect(client()).toBe(first);
    expect(client().getQueryData(["conversations"])).toEqual(["a"]);
  });

  it.each([
    ["another user", "private:user-b"],
    ["sign-out", "none"],
    ["a demo session", "demo:2026-12-22T10:00:00Z"],
  ])("never serves one identity's data to %s", (_name, next) => {
    identity.current = "private:user-a";
    const { client, rerender } = mount();
    const previous = client();
    previous.setQueryData(["conversations"], ["private data of user a"]);

    rerender(next);

    expect(client()).not.toBe(previous);
    expect(client().getQueryData(["conversations"])).toBeUndefined();
    expect(client().getQueryCache().getAll()).toHaveLength(0);
    // The previous identity's cache is gone, not merely unused.
    expect(previous.getQueryCache().getAll()).toHaveLength(0);
    expect(previous.getQueryData(["conversations"])).toBeUndefined();
  });

  it("does not let a late response for the old identity reach the new one", async () => {
    identity.current = "demo:2026-12-22T10:00:00Z";
    const { client, rerender } = mount();
    const old = client();
    let release: (value: string) => void = () => undefined;
    const pending = old
      .query({
        queryKey: ["conversations"],
        queryFn: () =>
          new Promise<string>((resolve) => {
            release = resolve;
          }),
      })
      .catch(() => "cancelled");

    rerender("private:user-b");
    release("data of the old identity");
    await pending;

    expect(client().getQueryData(["conversations"])).toBeUndefined();
    expect(old.getQueryCache().getAll()).toHaveLength(0);
  });

  it("drops the cache on unmount", () => {
    identity.current = "private:user-a";
    const { client, unmount } = mount();
    const current = client();
    current.setQueryData(["conversations"], ["a"]);

    unmount();

    expect(current.getQueryCache().getAll()).toHaveLength(0);
  });

  it("does not retry or refetch silently", () => {
    identity.current = "private:user-a";
    const { client } = mount();

    const options = client().getDefaultOptions();
    expect(options.queries?.retry).toBe(false);
    expect(options.queries?.refetchOnWindowFocus).toBe(false);
    expect(options.mutations?.retry).toBe(false);
  });
});
