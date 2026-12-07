import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "./App";

describe("App", () => {
  it("renders the application heading", () => {
    render(<App />);

    expect(
      screen.getByRole("heading", { level: 1, name: "AI Engineering Lab" }),
    ).toBeDefined();
  });

  it("renders its content inside the main landmark", () => {
    render(<App />);

    expect(screen.getByRole("main").textContent).toBe("AI Engineering Lab");
  });
});
