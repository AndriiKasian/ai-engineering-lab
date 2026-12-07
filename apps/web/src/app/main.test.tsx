// React Testing Library's act() marks the environment as an act() environment.
import { act, screen } from "@testing-library/react";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Records every root the bootstrap creates, so each test can unmount it.
const { roots } = vi.hoisted(() => ({ roots: [] as Root[] }));

vi.mock("react-dom/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react-dom/client")>();
  return {
    ...actual,
    createRoot: (...args: Parameters<typeof actual.createRoot>) => {
      const root = actual.createRoot(...args);
      roots.push(root);
      return root;
    },
  };
});

describe("bootstrap", () => {
  let consoleError: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    vi.resetModules();
    consoleError = vi.spyOn(console, "error");
  });

  afterEach(() => {
    // Unmount inside act() before the container leaves the document.
    for (const root of roots.splice(0)) {
      act(() => {
        root.unmount();
      });
    }
    expect(document.getElementById("root")?.childElementCount ?? 0).toBe(0);
    document.body.replaceChildren();
    // No act() warnings or React errors were logged.
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("mounts the application into #root", async () => {
    const container = document.createElement("div");
    container.id = "root";
    document.body.append(container);

    await act(async () => {
      await import("./main");
    });

    expect(
      screen.getByRole("heading", { name: "AI Engineering Lab" }),
    ).toBeDefined();
    expect(container.querySelector("main")).not.toBeNull();
    expect(roots).toHaveLength(1);
  });

  it("fails clearly when #root is missing", async () => {
    await expect(import("./main")).rejects.toThrow(
      "Root element #root not found",
    );
    expect(roots).toHaveLength(0);
  });
});
