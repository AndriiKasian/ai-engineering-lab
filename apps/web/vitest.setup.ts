import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest globals are disabled, so React Testing Library cannot register its
// automatic cleanup; unmount rendered trees after every test explicitly.
afterEach(() => {
  cleanup();
});

// jsdom does not implement ResizeObserver. Radix positioned content (Tooltip,
// via @radix-ui/react-use-size) requires it, so tests provide an inert one.
// Layout is never measured in jsdom; only its absence is shimmed.
if (!("ResizeObserver" in globalThis)) {
  class ResizeObserverShim {
    observe(): void {
      // No layout in jsdom: nothing to observe.
    }
    unobserve(): void {
      // No layout in jsdom: nothing to observe.
    }
    disconnect(): void {
      // No layout in jsdom: nothing to observe.
    }
  }
  globalThis.ResizeObserver = ResizeObserverShim;
}
