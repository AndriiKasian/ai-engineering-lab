import {
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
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

  it("keeps the same cache when an identity appears for the first time", () => {
    identity.current = "none";
    const { client, rerender } = mount();
    const first = client();

    rerender("private:user-a");

    // Nothing needing an identity ran for nobody: no remount, no new cache.
    expect(client()).toBe(first);
    first.setQueryData(["conversations"], ["a"]);

    rerender("none"); // signing out: a different matter
    expect(client()).not.toBe(first);
    expect(first.getQueryCache().getAll()).toHaveLength(0);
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

// Mounted observers (useQuery) must follow the identity: a TanStack Query
// observer binds to the client it was created with, so a replaced client alone
// would leave it showing the previous identity's cache.
describe("QueryProvider with mounted observers", () => {
  interface Fetch {
    identity: string;
    resolve: (value: string) => void;
  }

  function observed() {
    const fetches: Fetch[] = [];
    function Observer() {
      const { data, status } = useQuery({
        queryKey: ["conversations"],
        queryFn: () =>
          new Promise<string>((resolve) => {
            fetches.push({ identity: identity.current, resolve });
          }),
      });
      return <p>{status === "success" ? data : status}</p>;
    }
    // A new element each time: an identical element would not re-render.
    const tree = () => (
      <QueryProvider>
        <Observer />
      </QueryProvider>
    );
    const view = render(tree());
    const switchTo = (next: string) => {
      identity.current = next;
      view.rerender(tree());
    };
    const answer = async (index: number, value: string) => {
      await act(async () => {
        fetches[index]?.resolve(value);
        await Promise.resolve();
      });
    };
    return { fetches, switchTo, answer };
  }

  it("shows the previous identity's data to nobody, delayed responses included", async () => {
    identity.current = "private:user-a";
    const { fetches, switchTo, answer } = observed();
    await answer(0, "data of user a");
    expect(await screen.findByText("data of user a")).toBeDefined();

    switchTo("private:user-b");

    // The new identity starts empty and fetches for itself.
    expect(screen.queryByText("data of user a")).toBeNull();
    expect(screen.getByText("pending")).toBeDefined();
    expect(fetches.map((f) => f.identity)).toEqual([
      "private:user-a",
      "private:user-b",
    ]);

    await answer(1, "data of user b");
    expect(await screen.findByText("data of user b")).toBeDefined();
    expect(screen.queryByText("data of user a")).toBeNull();
  });

  it("ignores a response for the old identity that arrives after the switch", async () => {
    identity.current = "private:user-a";
    const { switchTo, answer } = observed(); // user a's request stays pending

    switchTo("private:user-b");
    await answer(0, "late data of user a");

    expect(screen.queryByText("late data of user a")).toBeNull();
    expect(screen.getByText("pending")).toBeDefined();

    await answer(1, "data of user b");
    expect(await screen.findByText("data of user b")).toBeDefined();
    expect(screen.queryByText("late data of user a")).toBeNull();
  });

  it("shows an error of one identity to no other", async () => {
    identity.current = "demo:2026-12-22T10:00:00Z";
    function Failing() {
      const { status } = useQuery({
        queryKey: ["x"],
        queryFn: () => Promise.reject(new Error("boom")),
      });
      return <p>{status}</p>;
    }
    const tree = () => (
      <QueryProvider>
        <Failing />
      </QueryProvider>
    );
    const view = render(tree());
    expect(await screen.findByText("error")).toBeDefined();

    identity.current = "private:user-b";
    view.rerender(tree());

    expect(screen.queryByText("error")).toBeNull();
  });
});
